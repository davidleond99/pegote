from odoo import models

# Documentos de identidad españoles de personas: el NIE empieza por X, Y o Z.
NIE_PREFIXES = ("X", "Y", "Z")


class ResPartner(models.Model):
    _inherit = "res.partner"

    def _get_pegote_tax_id(self):
        """Identificación fiscal tal y como la lee el cliente en sus documentos.

        Devuelve ``(etiqueta, número)``: «DNI»/«NIE» para personas españolas y la etiqueta
        del país («NIF») para empresas, sin el prefijo de país que añade la validación de IVA
        (``ES00000000T`` → ``00000000T``). ``(False, False)`` si no tiene.
        """
        self.ensure_one()
        partner = self.commercial_partner_id
        number = (partner.vat or "").strip()
        if not number:
            return False, False
        country = partner.country_id
        if country and number[:2].upper() == country.code:
            number = number[2:]
        if not partner.is_company and country.code == "ES":
            label = "NIE" if number[:1].upper() in NIE_PREFIXES else "DNI"
        else:
            label = country.vat_label or "NIF"
        return label, number
