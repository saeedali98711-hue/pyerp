"""Internal chat module: channels and messages between users/modules."""
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "الدردشة",
    "depends": ["base"],
}


class ChatChannel(BaseModel):
    _name = "chat.channel"
    _description = "قناة دردشة"
    name = f.Char(string="الاسم", required=True)
    channel_type = f.Selection([("group", "مجموعة"), ("direct", "مباشر")],
                               string="النوع", default="group")
    company_id = f.Many2one("res.company", string="الشركة")
    member_ids = f.Many2many("res.users", string="الأعضاء")
    active = f.Boolean(string="نشط", default=True)
    _order = "name"


class ChatMessage(BaseModel):
    _name = "chat.message"
    _description = "رسالة"
    channel_id = f.Many2one("chat.channel", string="القناة")
    user_id = f.Many2one("res.users", string="المستخدم")
    body = f.Text(string="الرسالة")
    date = f.Char(string="التاريخ")
    _order = "id"


def setup():
    if not ChatChannel.search([("name", "=", "عام")], limit=1):
        ch = ChatChannel.create({"name": "عام", "channel_type": "group"})
        # attach all current users
        users = registry.get("res.users").search([], limit=500)
        if users:
            ChatChannel.write(ch, {"member_ids": users})