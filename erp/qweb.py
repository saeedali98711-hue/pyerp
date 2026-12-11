"""QWeb-like template engine for PyERP reports.

Tree interpreter (rewritten from the old code-generator, which crashed on
numeric/None values, dropped literal attributes and text, rendered <t>
tags literally, and ignored t-else/t-elif).

Supported directives:
- t-esc / t-raw (value expressions; missing/invalid -> empty string)
- t-if / t-elif / t-else sibling chains
- t-foreach / t-as with `loop` (index 1-based, index0, first, last)
- t-set / t-value (and inner-content capture when t-value is absent)
- t-att-* / t-attf-*, t-call (sub-template by key)
- transparent <t> elements, <templates> fragment root
Expressions are evaluated through an AST whitelist (no dunders, method
calls limited to a safe set) with dict values wrapped for attribute
access ($doc.name, comparisons, .format(), strftime, ...).
"""
import ast
import datetime as _dtmod
import html
import re
import types
from typing import Any, Dict, List, Optional

from lxml import etree


class QWebException(Exception):
    pass


_SAFE_NODES = (
    ast.Expression, ast.Name, ast.Load, ast.Attribute, ast.Subscript, ast.Slice,
    ast.Constant, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp,
    ast.Call, ast.List, ast.Tuple, ast.Dict,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
    ast.USub, ast.UAdd, ast.Not, ast.Invert,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn,
    ast.Is, ast.IsNot, ast.And, ast.Or,
)
_ALLOWED_CALL_ATTRS = {
    "format", "strftime", "now", "today", "get", "keys", "values", "items",
    "upper", "lower", "title", "capitalize", "strip", "lstrip", "rstrip",
    "replace", "join", "split",
}
_DEFAULT_HELPERS = {
    "len": len, "str": str, "int": int, "float": float, "round": round,
    "abs": abs, "min": min, "max": max, "sum": sum, "bool": bool,
}
_VOID_TAGS = {"br", "hr", "img", "input", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}
_RAW_TAGS = {"style", "script"}
_MISSING = object()


class _Box:
    """Dict wrapper allowing attribute access; missing keys -> None."""

    __slots__ = ("_d",)

    def __init__(self, d):
        object.__setattr__(self, "_d", d if isinstance(d, dict) else {})

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _wrap(self._d.get(name))

    def __getitem__(self, key):
        return _wrap(self._d[key])

    def get(self, key, default=None):
        return _wrap(self._d.get(key, default))

    def keys(self):
        return self._d.keys()

    def items(self):
        return [(k, _wrap(v)) for k, v in self._d.items()]

    def values(self):
        return [_wrap(v) for v in self._d.values()]

    def __contains__(self, key):
        return key in self._d

    def __bool__(self):
        return bool(self._d)

    def __len__(self):
        return len(self._d)

    def __repr__(self):
        return repr(self._d)


class _Loop:
    __slots__ = ("index", "index0", "first", "last", "odd", "even", "length")

    def __init__(self, index0, length):
        self.index = index0 + 1
        self.index0 = index0
        self.first = index0 == 0
        self.last = index0 == length - 1
        self.odd = index0 % 2 == 0
        self.even = not self.odd
        self.length = length


class _Ctx(dict):
    """Eval locals: unknown names resolve to None instead of NameError."""

    def __missing__(self, key):
        return None


def _wrap(v):
    if isinstance(v, dict):
        return _Box(v)
    if isinstance(v, list):
        return [_wrap(x) for x in v]
    if isinstance(v, tuple):
        return tuple(_wrap(x) for x in v)
    return v


def _local(tag) -> str:
    if isinstance(tag, str) and tag.startswith("{"):
        return tag.split("}", 1)[-1]
    return tag if isinstance(tag, str) else ""


class QWebEngine:
    def __init__(self, env: Dict[str, Any] = None):
        self.env = env or {}
        self._templates: Dict[str, etree._Element] = {}

    # ------------------------------------------------------------- loading
    def load_template(self, key: str, arch: str):
        if not arch or not arch.strip().startswith("<"):
            raise QWebException("Template must be XML/HTML")
        parser = etree.XMLParser(remove_blank_text=True, resolve_entities=False, recover=True)
        try:
            root = etree.fromstring(arch.encode("utf-8"), parser)
        except etree.XMLSyntaxError:
            parser = etree.HTMLParser(remove_blank_text=True, recover=True)
            try:
                root = etree.fromstring(arch.encode("utf-8"), parser)
            except etree.XMLSyntaxError as e:
                raise QWebException(f"Invalid XML: {e}")
        self._templates[key] = root

    def get_template(self, key: str) -> Optional[etree._Element]:
        return self._templates.get(key)

    def render(self, key: str, values: Dict[str, Any]) -> str:
        if key not in self._templates:
            raise QWebException(f"Template not found: {key}")
        ctx = _Ctx()
        for k, v in (values or {}).items():
            ctx[k] = _wrap(v)
        # Legacy contexts pass the datetime *class* as `time`, while Odoo
        # templates use time.datetime.now() / time.strftime(...). Shim it.
        _time = ctx.get("time")
        if isinstance(_time, type) and hasattr(_time, "now") and not hasattr(_time, "datetime"):
            ctx["time"] = types.SimpleNamespace(
                datetime=_time, date=_dtmod.date, time=_dtmod.time,
                timedelta=_dtmod.timedelta, now=_time.now, today=_time.today,
                strftime=_dtmod.datetime.now().strftime,
            )
        for k, v in _DEFAULT_HELPERS.items():
            ctx.setdefault(k, v)
        out: List[str] = []
        self._render_any(self._templates[key], ctx, out)
        return "".join(out)

    # ---------------------------------------------------------- expressions
    def _eval(self, expr, ctx):
        if expr is None:
            return None
        expr = re.sub(r"\$([A-Za-z_]\w*)", r"\1", str(expr).strip())
        if not expr:
            return None
        try:
            tree = ast.parse(expr, mode="eval")
        except SyntaxError:
            return None
        for node in ast.walk(tree):
            if not isinstance(node, _SAFE_NODES):
                return None
            if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
                return None
            if isinstance(node, ast.Name) and node.id.startswith("_"):
                return None
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Attribute):
                    if func.attr not in _ALLOWED_CALL_ATTRS:
                        return None
                elif isinstance(func, ast.Name):
                    if func.id not in _DEFAULT_HELPERS and not callable(ctx.get(func.id)):
                        return None
                else:
                    return None
        try:
            # __import__ is provided for C-level lazy imports (e.g.
            # datetime.strftime imports the time module via the calling
            # frame); template expressions cannot reach it because the AST
            # whitelist rejects underscore names and non-whitelisted calls.
            g = {"__builtins__": {"__import__": __import__}}
            return eval(compile(tree, "<qweb>", "eval"), g, ctx)
        except Exception:
            return None

    # ------------------------------------------------------------ rendering
    def _render_any(self, node, ctx, out):
        if _local(node.tag) == "templates":
            self._render_children(node, ctx, out)
        else:
            self._render_element(node, ctx, out)
            if node.tail:
                out.append(html.escape(node.tail))

    def _render_children(self, parent, ctx, out):
        chain_active = False
        chain_taken = False
        for child in parent:
            if not isinstance(child.tag, str):
                continue  # comments / PIs
            t_elif = child.get("t-elif")
            t_else = child.get("t-else")
            t_if = child.get("t-if")
            if t_elif is not None or t_else is not None:
                if chain_active and not chain_taken:
                    take = True if t_else is not None else bool(self._eval(t_elif, ctx))
                    if take:
                        self._render_element(child, ctx, out)
                        chain_taken = True
            elif t_if is not None:
                chain_active = True
                chain_taken = False
                if self._eval(t_if, ctx):
                    self._render_element(child, ctx, out)
                    chain_taken = True
            else:
                chain_active = False
                chain_taken = False
                self._render_element(child, ctx, out)
            if child.tail:
                out.append(html.escape(child.tail))

    def _render_element(self, node, ctx, out):
        # t-set (with or without t-value)
        t_set = node.get("t-set")
        if t_set:
            t_value = node.get("t-value")
            if t_value is not None:
                ctx[t_set] = self._eval(t_value, ctx)
            else:
                buf: List[str] = []
                self._render_children(node, ctx, buf)
                ctx[t_set] = "".join(buf)
                return

        # t-foreach
        t_foreach = node.get("t-foreach")
        if t_foreach is not None:
            items = self._eval(t_foreach, ctx)
            if not isinstance(items, (list, tuple)):
                items = [items] if items else []
            var = node.get("t-as") or "item"
            saved_var = ctx.get(var, _MISSING)
            saved_loop = ctx.get("loop", _MISSING)
            items = list(items)
            for i, item in enumerate(items):
                ctx[var] = _wrap(item)
                ctx["loop"] = _Loop(i, len(items))
                self._render_body(node, ctx, out)
            if saved_var is _MISSING:
                ctx.pop(var, None)
            else:
                ctx[var] = saved_var
            if saved_loop is _MISSING:
                ctx.pop("loop", None)
            else:
                ctx["loop"] = saved_loop
            return

        self._render_body(node, ctx, out)

    def _render_body(self, node, ctx, out):
        tag = _local(node.tag)

        t_call = node.get("t-call")
        if t_call is not None:
            out.append(self._render_sub(t_call, ctx))
            return

        t_esc = node.get("t-esc")
        t_raw = node.get("t-raw")

        if tag == "t":  # transparent element
            if t_esc is not None:
                out.append(self._esc(self._eval(t_esc, ctx)))
            elif t_raw is not None:
                v = self._eval(t_raw, ctx)
                out.append("" if v is None else str(v))
            else:
                if node.text:
                    out.append(html.escape(node.text))
                self._render_children(node, ctx, out)
            return

        attrs = self._render_attrs(node, ctx)
        if tag in _VOID_TAGS:
            out.append(f"<{tag}{attrs}/>")
            return
        out.append(f"<{tag}{attrs}>")
        if tag in _RAW_TAGS:
            out.append("".join(node.itertext()))
        elif t_esc is not None:
            out.append(self._esc(self._eval(t_esc, ctx)))
        elif t_raw is not None:
            v = self._eval(t_raw, ctx)
            out.append("" if v is None else str(v))
        else:
            if node.text:
                out.append(html.escape(node.text))
            self._render_children(node, ctx, out)
        out.append(f"</{tag}>")

    def _render_attrs(self, node, ctx) -> str:
        parts = []
        for name, value in node.attrib.items():
            if name.startswith("t-attf-"):
                real = name[7:]
                rendered = re.sub(r"\{\{(.+?)\}\}",
                                  lambda m: "" if (v := self._eval(m.group(1), ctx)) is None else str(v),
                                  value, flags=re.DOTALL)
                parts.append(f'{real}="{html.escape(rendered, quote=True)}"')
            elif name.startswith("t-att-"):
                real = name[6:]
                v = self._eval(value, ctx)
                if v is not None and v is not False:
                    parts.append(f'{real}="{html.escape(str(v), quote=True)}"')
            elif name.startswith("t-"):
                continue
            else:
                parts.append(f'{name}="{html.escape(value, quote=True)}"')
        return (" " + " ".join(parts)) if parts else ""

    def _esc(self, v) -> str:
        return "" if v is None else html.escape(str(v))

    def _render_sub(self, template_key: str, ctx) -> str:
        root = self._templates.get(template_key)
        if root is None:
            return f"<!-- Template not found: {template_key} -->"
        out: List[str] = []
        self._render_any(root, ctx, out)
        return "".join(out)


# Helper functions for report rendering
def render_report(template_key: str, model: str, ids: List[int], env: Dict) -> str:
    """Render a report for given record IDs."""
    QWebModel = env.get("ir.qweb")
    ReportModel = env.get("ir.actions.report")
    if not QWebModel or not ReportModel:
        raise QWebException("Report models not available")

    report_ids = ReportModel.search([["report_name", "=", template_key]])
    if not report_ids:
        raise QWebException(f"Report not found: {template_key}")
    report = ReportModel.read(report_ids)[0]

    template_ids = QWebModel.search([["key", "=", template_key]])
    if not template_ids:
        raise QWebException(f"Template not found: {template_key}")
    template = QWebModel.read(template_ids)[0]

    ModelClass = env.get(model)
    if not ModelClass:
        raise QWebException(f"Model not found: {model}")

    records = ModelClass.read(ids)
    if report.get("multi"):
        values = {"docs": records, "doc_ids": ids, "doc_model": model}
    else:
        values = {"doc": records[0] if records else None, "doc_ids": ids, "doc_model": model}

    values.update({
        "user": env.get("user"),
        "company": env.get("company"),
        "time": __import__("datetime").datetime,
        "format_date": lambda d: d.strftime("%Y-%m-%d") if d else "",
        "format_amount": lambda a: f"{a:,.2f}" if a else "0.00",
    })

    engine = QWebEngine(env)
    engine.load_template(template_key, template["arch"])
    return engine.render(template_key, values)


def build_pdf_from_html(html_content: str, paperformat: dict = None, values: dict = None) -> bytes:
    """Convert report content to PDF using reportlab (official engine).

    weasyprint was retired: it needs native GTK libraries that are
    unreliable on Windows. When structured values are available, build
    the Odoo-style reportlab report; otherwise extract text from HTML.
    """
    from . import pdf

    if values:
        return pdf.build_report(values, paperformat)

    import re
    text = re.sub(r'<script.*?</script>', '', html_content or "", flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r'<style.*?</style>', '', text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r'<br\s*/?>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'<p[^>]*>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'</p>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'<div[^>]*>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'</div>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'<[^>]+>', '', text)
    text = html.unescape(text)

    return pdf.build("Report", [("", [[text]])])
