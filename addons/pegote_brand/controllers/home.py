from urllib.parse import urlencode

from odoo import http
from odoo.http import request

from odoo.addons.web.controllers.home import Home
from odoo.addons.web.controllers.utils import ensure_db, is_user_internal

TEAM_LOGIN = "/equipo"

# Aviso al rechazar un acceso que no es del equipo (?pg_aviso=…).
NOTICES = {
    "solo_equipo": ("error", "Este acceso es solo para el equipo de Pegote."),
}


class PegoteHome(Home):
    """Un solo acceso, el del equipo, en ``/equipo``.

    El cliente no tiene cuenta: paga y ve su presupuesto con el enlace (con token) que le
    llega por Instagram o por correo. ``/web/login``, al que Odoo manda cuando hace falta
    sesión, lleva a ``/equipo`` con los mismos parámetros. Solo entran usuarios internos: si
    no lo es, se cierra la sesión recién abierta y se vuelve al acceso con un aviso.
    """

    @http.route()
    def web_client(self, s_action=None, **kw):
        if not request.session.uid:
            ensure_db()
            return request.redirect_query(TEAM_LOGIN, query={"redirect": request.httprequest.full_path}, code=303)
        return super().web_client(s_action=s_action, **kw)

    @http.route()
    def web_login(self, redirect=None, **kw):
        if request.httprequest.method == "GET" and not getattr(request, "pegote_team_login", False):
            return request.redirect_query(TEAM_LOGIN, query=request.params, code=303)
        response = super().web_login(redirect=redirect, **kw)
        if not response.is_qweb:
            return response
        response.qcontext["signup_enabled"] = False
        notice = NOTICES.get(request.params.get("pg_aviso"))
        if notice and request.httprequest.method == "GET":
            key, text = notice
            response.qcontext[key] = text
        return response

    @http.route(TEAM_LOGIN, type="http", auth="none", readonly=False, sitemap=False)
    def pegote_team_login(self, redirect=None, **kw):
        ensure_db()
        if request.httprequest.method == "GET" and request.session.uid and is_user_internal(request.session.uid):
            return request.redirect(redirect or "/odoo")
        request.pegote_team_login = True
        return self.web_login(redirect=redirect, **kw)

    def _login_redirect(self, uid, redirect=None):
        if not is_user_internal(uid):
            # Deshace la sesión recién abierta (completa o a falta del segundo factor).
            request.session.logout(keep_db=True)
            return f"{TEAM_LOGIN}?{urlencode({'pg_aviso': 'solo_equipo'})}"
        return super()._login_redirect(uid, redirect=redirect)
