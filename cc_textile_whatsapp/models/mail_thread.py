from odoo import models

from odoo.addons.mail.tools.discuss import Store


class MailThread(models.AbstractModel):
    _inherit = "mail.thread"

    def _thread_to_store(self, store: Store, fields, *, request_list=None):
        super()._thread_to_store(store, fields, request_list=request_list)
        if request_list:
            can_send = self.env["cc.wp.reports"]._can_use_whatsapp(self._name)
            store.add(self, {"canSendWhatsapp": can_send}, as_thread=True)

    def _whatsapp_send_report(self, code, values=None, category=False):
        """Convenience: send a WhatsApp report (by code) for the records in self."""
        report = self.env["cc.wp.reports"]._get_report(code)
        if not report:
            return self.env["cc.wp.message"]
        return report.send(self, values=values, category=category)
