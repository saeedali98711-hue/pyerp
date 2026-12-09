"""QWeb-like template engine for PyERP reports.
Simplified implementation supporting:
- t-foreach, t-if, t-esc, t-raw, t-set, t-call
- Inheritance with t-extend, t-replace, t-inner, t-prepend, t-append
- Translation support (optional)
"""
import re
import html
from typing import Any, Dict, List, Optional, Callable
from lxml import etree


class QWebException(Exception):
    pass


class QWebEngine:
    def __init__(self, env: Dict[str, Any]):
        self.env = env
        self._templates: Dict[str, etree._Element] = {}
        self._compiled: Dict[str, Callable] = {}
        
    def load_template(self, key: str, arch: str):
        """Load and parse a QWeb template from XML/HTML string."""
        # Wrap in a root element if not already
        if not arch.strip().startswith("<"):
            raise QWebException("Template must be XML/HTML")
        try:
            parser = etree.XMLParser(remove_blank_text=True, resolve_entities=False, recover=True)
            root = etree.fromstring(arch.encode("utf-8"), parser=parser)
        except etree.XMLSyntaxError:
            # Fallback: try HTML parser (more lenient for templates stored in DB)
            try:
                parser = etree.HTMLParser(remove_blank_text=True, recover=True)
                root = etree.fromstring(arch.encode("utf-8"), parser=parser)
            except etree.XMLSyntaxError as e:
                raise QWebException(f"Invalid XML: {e}")
        self._templates[key] = root
        self._compiled.pop(key, None)
    
    def get_template(self, key: str) -> Optional[etree._Element]:
        return self._templates.get(key)
    
    def render(self, key: str, values: Dict[str, Any]) -> str:
        """Render a template with given values."""
        if key not in self._templates:
            raise QWebException(f"Template not found: {key}")
        if key not in self._compiled:
            self._compiled[key] = self._compile(self._templates[key])
        return self._compiled[key](values)
    
    def _compile(self, node: etree._Element) -> Callable[[Dict], str]:
        """Compile a template node into a render function."""
        code_parts = ["def render(values):", "    out = []", "    _esc = html.escape"]
        self._compile_node(node, code_parts, indent=1)
        code_parts.append("    return ''.join(out)")
        code = "\n".join(code_parts)
        namespace = {"html": html, "values": None, "QWebException": QWebException, "self": self}
        exec(code, namespace)
        return namespace["render"]
    
    def _compile_node(self, node: etree._Element, code_parts: List[str], indent: int):
        """Recursively compile a node and its children."""
        prefix = "    " * indent
        tag = node.tag
        
        # Handle special QWeb directives
        if tag.startswith("{"):
            # Namespace - use local name
            tag = tag.split("}")[-1]
        
        # t-foreach
        t_foreach = node.get("t-foreach")
        t_as = node.get("t-as")
        if t_foreach:
            code_parts.append(f"{prefix}for {t_as} in (values.get('{t_foreach}') or []):")
            indent += 1
            prefix = "    " * indent
            # Process children with new context
            for child in node:
                self._compile_node(child, code_parts, indent)
            # Text content
            if node.text and node.text.strip():
                code_parts.append(f"{prefix}out.append(_esc({self._expr(node.text.strip())}))")
            # Tail
            if node.tail and node.tail.strip():
                code_parts.append(f"{prefix}out.append(_esc({self._expr(node.tail.strip())}))")
            return
        
        # t-if
        t_if = node.get("t-if")
        if t_if:
            code_parts.append(f"{prefix}if {self._expr(t_if)}:")
            indent += 1
            prefix = "    " * indent
        
        # t-set
        t_set = node.get("t-set")
        t_value = node.get("t-value")
        if t_set and t_value:
            code_parts.append(f"{prefix}values['{t_set}'] = {self._expr(t_value)}")
        
        # t-call
        t_call = node.get("t-call")
        if t_call:
            code_parts.append(f"{prefix}out.append(self._render_sub('{t_call}', values))")
        
        # Regular element
        if not (t_foreach or t_call):
            # Opening tag with attributes
            attrs = self._compile_attributes(node, code_parts, indent, return_str=True)
            if attrs:
                code_parts.append(f"{prefix}out.append('<{tag} ' + {attrs} + '>')")
            else:
                code_parts.append(f"{prefix}out.append('<{tag}>')")
            
            # Text content
            if node.text and node.text.strip():
                t_esc = node.get("t-esc")
                t_raw = node.get("t-raw")
                if t_esc:
                    code_parts.append(f"{prefix}out.append(_esc({self._expr(t_esc)}))")
                elif t_raw:
                    code_parts.append(f"{prefix}out.append(str({self._expr(t_raw)}))")
                else:
                    code_parts.append(f"{prefix}out.append(_esc({self._expr(node.text.strip())}))")
            
            # Children
            for child in node:
                self._compile_node(child, code_parts, indent)
            
            # Closing tag
            code_parts.append(f"{prefix}out.append('</{tag}>')")
            
            # Tail
            if node.tail and node.tail.strip():
                code_parts.append(f"{prefix}out.append(_esc({self._expr(node.tail.strip())}))")
        
        # Close t-if (handled by Python indentation)
    
    def _compile_attributes(self, node: etree._Element, code_parts: List[str], indent: int, return_str: bool = False) -> Optional[str]:
        """Compile element attributes, handling t-att-* directives."""
        prefix = "    " * indent
        attr_parts = []
        for attr_name, attr_value in node.attrib.items():
            if attr_name.startswith("t-att-"):
                real_name = attr_name[6:]  # remove t-att-
                attr_parts.append(f"'{real_name}=\"' + _esc({self._expr(attr_value)}) + '\"'")
            elif attr_name.startswith("t-") or attr_name in ("t-foreach", "t-as", "t-if", "t-set", "t-value", "t-call", "t-esc", "t-raw"):
                continue  # Skip QWeb directives
            else:
                # Regular attribute
                attr_parts.append(f"'{attr_name}=\"' + _esc({self._expr(attr_value)}) + '\"'")
        
        if not attr_parts:
            return None
        
        attrs_code = " + ' ' + ".join(attr_parts)
        if return_str:
            return attrs_code
        else:
            code_parts.append(f"{prefix}attrs_str = {attrs_code}")
            return "attrs_str"
    
    def _expr(self, expr: str) -> str:
        """Convert QWeb expression to Python expression."""
        expr = expr.strip()
        
        # Handle $variable or $variable.field
        if expr.startswith("$"):
            var = expr[1:]
            parts = var.split(".")
            if len(parts) == 1:
                return f"values.get('{var}')"
            else:
                return f"self._nav(values.get('{parts[0]}'), {parts[1:]})"
        
        # String literal
        if (expr.startswith('"') and expr.endswith('"')) or (expr.startswith("'") and expr.endswith("'")):
            return expr
        
        # Number
        try:
            float(expr)
            return expr
        except ValueError:
            pass
        
        # Boolean/None
        if expr in ("True", "False", "None"):
            return expr
        
        # Assume it's a values key
        return f"values.get('{expr}')"
    
    def _nav(self, obj: Any, path: List[str]) -> Any:
        """Navigate object attribute/path."""
        if obj is None:
            return None
        for p in path:
            if hasattr(obj, p):
                obj = getattr(obj, p)
            elif isinstance(obj, dict):
                obj = obj.get(p)
            else:
                return None
            if obj is None:
                return None
        return obj
    
    def _render_sub(self, template_key: str, values: Dict) -> str:
        """Render a sub-template (t-call)."""
        if template_key not in self._templates:
            return f"<!-- Template not found: {template_key} -->"
        if template_key not in self._compiled:
            self._compiled[template_key] = self._compile(self._templates[template_key])
        return self._compiled[template_key](values)


# Helper functions for report rendering
def render_report(template_key: str, model: str, ids: List[int], env: Dict) -> str:
    """Render a report for given record IDs."""
    # Load template from database
    QWebModel = env.get("ir.qweb")
    ReportModel = env.get("ir.actions.report")
    if not QWebModel or not ReportModel:
        raise QWebException("Report models not available")
    
    # Get report definition
    report_ids = ReportModel.search([["report_name", "=", template_key]])
    if not report_ids:
        raise QWebException(f"Report not found: {template_key}")
    report = ReportModel.read(report_ids)[0]
    
    # Get template
    template_ids = QWebModel.search([["key", "=", template_key]])
    if not template_ids:
        raise QWebException(f"Template not found: {template_key}")
    template = QWebModel.read(template_ids)[0]
    
    # Prepare environment
    ModelClass = env.get(model)
    if not ModelClass:
        raise QWebException(f"Model not found: {model}")
    
    records = ModelClass.read(ids)
    if report.get("multi"):
        values = {"docs": records, "doc_ids": ids, "doc_model": model}
    else:
        values = {"doc": records[0] if records else None, "doc_ids": ids, "doc_model": model}
    
    # Add common helpers
    values.update({
        "user": env.get("user"),
        "company": env.get("company"),
        "time": __import__("datetime").datetime,
        "format_date": lambda d: d.strftime("%Y-%m-%d") if d else "",
        "format_amount": lambda a: f"{a:,.2f}" if a else "0.00",
    })
    
    # Create engine and render
    engine = QWebEngine(env)
    engine.load_template(template_key, template["arch"])
    return engine.render(template_key, values)


def build_pdf_from_html(html_content: str, paperformat: dict = None, values: dict = None) -> bytes:
    """Convert HTML to PDF using weasyprint (full CSS support) with fallback to reportlab."""
    # Try weasyprint first for proper HTML/CSS rendering
    try:
        from weasyprint import HTML, CSS
        from weasyprint.text.fonts import FontConfiguration
        
        page_size = "A4"
        margin_top = "20mm"
        margin_bottom = "20mm"
        margin_left = "15mm"
        margin_right = "15mm"
        orientation = "portrait"
        
        if paperformat:
            page_size = paperformat.get("format", "A4")
            orientation = paperformat.get("orientation", "Portrait").lower()
            margin_top = f"{paperformat.get('margin_top', 20)}mm"
            margin_bottom = f"{paperformat.get('margin_bottom', 20)}mm"
            margin_left = f"{paperformat.get('margin_left', 15)}mm"
            margin_right = f"{paperformat.get('margin_right', 15)}mm"
        
        page_css = f"""
            @page {{
                size: {page_size} {orientation};
                margin-top: {margin_top};
                margin-bottom: {margin_bottom};
                margin-left: {margin_left};
                margin-right: {margin_right};
            }}
            @font-face {{
                font-family: 'Amiri';
                src: url('file:///C:/Windows/Fonts/tahoma.ttf');
            }}
            body {{
                font-family: 'Amiri', 'Tahoma', 'Arial', sans-serif;
                direction: rtl;
            }}
        """
        
        font_config = FontConfiguration()
        html_doc = HTML(string=html_content, base_url=".")
        css_doc = CSS(string=page_css, font_config=font_config)
        
        return html_doc.write_pdf(stylesheets=[css_doc], font_config=font_config)
        
    except Exception as e:
        import logging
        logging.warning(f"Weasyprint failed, falling back to reportlab: {e}")
        from . import pdf
        
        # If structured values are available, build a proper Odoo-style reportlab PDF
        if values:
            return pdf.build_report(values, paperformat)
        
        import re
        text = re.sub(r'<script.*?</script>', '', html_content, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r'<style.*?</style>', '', text, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r'<br\s*/?>', '\n', text, flags=re.IGNORECASE)
        text = re.sub(r'<p[^>]*>', '\n', text, flags=re.IGNORECASE)
        text = re.sub(r'</p>', '\n', text, flags=re.IGNORECASE)
        text = re.sub(r'<div[^>]*>', '\n', text, flags=re.IGNORECASE)
        text = re.sub(r'</div>', '\n', text, flags=re.IGNORECASE)
        text = re.sub(r'<[^>]+>', '', text)
        text = html.unescape(text)
        
        return pdf.build("Report", [("", [[text]])])