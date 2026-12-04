# -*- coding: utf-8 -*-
{
    "name": "PrimeTech Transferts de fonds",
    "version": "18.0.1.1.0",
    "category": "Accounting/Accounting",
    "summary": "Transferts de fonds entre journaux de trésorerie avec écritures comptables validées",
    "description": """
Transferts de fonds entre deux journaux de banque ou de caisse
(espèces, Orange Money, MTN MoMo, banques) :

* écriture comptable générée et validée automatiquement ;
* contrôle du solde disponible sur les caisses et portefeuilles mobiles ;
* consultation en liste, kanban, pivot et graphique ;
* ordre de transfert et rapport périodique imprimables.
    """,
    "author": "PrimeTech",
    "website": "https://primetech.cm",
    "license": "LGPL-3",
    "depends": ["account", "mail"],
    "data": [
        "security/fund_transfer_security.xml",
        "security/ir.model.access.csv",
        "data/fund_transfer_sequence.xml",
        "report/fund_transfer_reports.xml",
        "report/fund_transfer_templates.xml",
        "views/fund_transfer_views.xml",
        "wizard/fund_transfer_report_wizard_views.xml",
        "views/fund_transfer_menus.xml",
    ],
    "installable": True,
    "application": False,
}
