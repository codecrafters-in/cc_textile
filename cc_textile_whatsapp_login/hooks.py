def post_init_hook(env):
    """Enable WhatsApp login by default on install.

    Done in a hook (not a data record) because the parameter may already exist
    in the database; ``set_param`` is a safe get-or-create. Only sets it when
    unset, so an admin who later disables it is respected on re-install.
    """
    icp = env["ir.config_parameter"].sudo()
    if not icp.get_param("cc_textile_whatsapp_login.enabled"):
        icp.set_param("cc_textile_whatsapp_login.enabled", "True")
