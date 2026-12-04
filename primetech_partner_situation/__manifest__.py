# -*- coding: utf-8 -*-
{
    "name": "PrimeTech Situation des partenaires",
    "version": "18.0.1.0.0",
    "category": "Accounting/Accounting",
    "summary": "Situation périodique des partenaires avec le détail de leurs opérations",
    "description": """
Rapport imprimable (aperçu + PDF) de la situation des clients et fournisseurs sur
une période : solde initial, débits, crédits, solde à date, puis le détail des
opérations (ventes, achats, règlements) de chaque partenaire.
Menu : Facturation > Comptabilité > Situation des partenaires.
    """,
    "author": "PrimeTech",
    "website": "https://primetech.cm",
    "license": "LGPL-3",
    "depends": ["account"],
    "data": [
        "security/ir.model.access.csv",
        "report/partner_situation_report.xml",
        "wizard/partner_situation_report_views.xml",
    ],
    "installable": True,
    "application": False,
}
