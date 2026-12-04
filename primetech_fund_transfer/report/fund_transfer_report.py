from odoo import api, models


class PrimetechFundTransferPeriodReport(models.AbstractModel):
    _name = "report.primetech_fund_transfer.report_fund_transfer_period"
    _description = "Rapport des transferts de fonds (période)"

    @api.model
    def _get_report_values(self, docids, data=None):
        wizard = self.env["primetech.fund.transfer.report.wizard"].browse(docids).exists()
        wizard.ensure_one()
        transfers = wizard._get_transfers()
        posted = transfers.filtered(lambda t: t.state == "posted")
        return {
            "doc_ids": wizard.ids,
            "doc_model": wizard._name,
            "docs": wizard,
            "company": wizard.company_id,
            "transfers": transfers,
            "journal_summary": wizard._get_journal_summary(transfers),
            "total_posted": sum(posted.mapped("amount")),
            "count_posted": len(posted),
            "currency": wizard.company_id.currency_id,
        }
