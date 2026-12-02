from odoo.tests import TransactionCase, tagged

from odoo.addons.pegote_brand.brand_defaults import COMPANY_COLORS, apply_taller_brand


@tagged("post_install", "-at_install", "pegote")
class TestBrandDefaults(TransactionCase):
    """Migración 19.0.1.5.0: del sistema Modernist al Taller en bases de datos ya instaladas."""

    def test_modernist_colors_become_taller(self):
        company = self.env.ref("base.main_company")
        company.write({field: old for field, (old, _new) in COMPANY_COLORS.items()})
        company.logo = False
        apply_taller_brand(self.env)
        for field, (_old, new) in COMPANY_COLORS.items():
            self.assertEqual(company[field], new, field)
        self.assertTrue(company.logo)
        self.assertEqual(self.env.ref("base.partner_root").image_1920, company.logo)

    def test_manual_colors_are_kept(self):
        company = self.env.ref("base.main_company")
        company.primary_color = "#123456"
        apply_taller_brand(self.env)
        self.assertEqual(company.primary_color, "#123456")
        self.assertEqual(company.email_secondary_color, "#a3161f")
