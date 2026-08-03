# WhatsApp Login Setup Guide

This addon makes WhatsApp OTP the default customer login method and keeps email/password login as a fallback.

## 1. What This Login Flow Does

- Default `/web/login` shows WhatsApp login.
- The customer enters a WhatsApp number and receives an OTP through Interakt.
- Odoo verifies the OTP and creates a normal Odoo session.
- Existing portal customers are matched by the normalized phone on their contact.
- New WhatsApp numbers can auto-create portal customers if the setting is enabled.
- Internal/admin users cannot log in by WhatsApp. They must use email/password.
- Customers can switch to email/password from the login page, and switch back to WhatsApp.

## 2. Interakt Setup

1. Open Interakt and confirm WhatsApp Business API is active for the account.
2. Get the API key from Interakt Developer Settings:
   `https://app.interakt.ai/settings/developer-setting`
3. Create or sync a WhatsApp Authentication template.
   - Interakt currently says Authentication templates may need to be created in Facebook Business Manager and then synced into Interakt.
   - After sync, use the template code name from the Interakt template URL:
     `https://app.interakt.ai/template/<template_code_name>/view`
4. Use a Copy Code Authentication template for website login.
   - One-tap and zero-tap flows are Android-app oriented and are not needed for this Odoo website login.
5. Make sure the template language code matches the template language, for example `en`.

Important Interakt API rules:

- Endpoint: `https://api.interakt.ai/v1/public/message/`
- Method: `POST`
- Header: `Authorization: Basic <API_KEY>`
- Header: `Content-Type: application/json`
- Message `type` must be `Template`.
- The same OTP code must be sent in both `bodyValues` and `buttonValues`.
- OTP code length must be 15 characters or less. This addon sends 6 digits.

Interakt reference docs:

- Authentication templates: `https://www.interakt.shop/resource-center/send-whatsapp-authentication-template/`
- Send template API: `https://www.interakt.shop/resource-center/how-to-send-whatsapp-templates-using-apis-webhooks/`

## 3. Odoo Setup

1. Install or update the addon:

   ```bash
   ../odoo/.venv19/bin/python ../odoo/odoo-bin \
     -d <database> \
     --addons-path=.,../odoo/addons,../enterprise \
     -i cc_textile_whatsapp_login \
     --stop-after-init
   ```

   For an already installed addon, use `-u cc_textile_whatsapp_login`.

2. Open Odoo as an administrator.
3. Go to Website settings.
4. Find the `WhatsApp Login` setting.
5. Fill these fields:
   - Enable WhatsApp Login: enabled
   - Interakt API Key: API key from Interakt Developer Settings
   - Authentication Template: Interakt template code name
   - Template Language: usually `en`
   - Default Country Code: usually `+91`
   - OTP Validity Minutes: default `5`
   - Resend Cooldown Seconds: default `60`
   - Max OTP Attempts: default `5`
   - Auto-create Portal Customers: enabled if new WhatsApp users should become portal customers automatically
   - Webhook Secret: optional for now
6. Save settings.

## 4. Existing Customer Setup

Existing users can log in by WhatsApp when their linked contact has the right number.

Checklist for an existing customer:

1. Open the customer contact.
2. Confirm the contact has `Phone` set, for example `+91 98765 43210`.
3. Confirm the contact has one portal user linked.
4. Update the addon once so the post-init hook backfills normalized WhatsApp phones:

   ```bash
   ../odoo/.venv19/bin/python ../odoo/odoo-bin \
     -d <database> \
     --addons-path=.,../odoo/addons,../enterprise \
     -u cc_textile_whatsapp_login \
     --stop-after-init
   ```

5. The customer can now open `/web/login`, enter the same WhatsApp number, receive OTP, and log in.

If a customer cannot log in:

- Check whether two contacts/users share the same WhatsApp number.
- Check whether the number is linked to an internal/admin user.
- Check whether the phone has the country code.
- Check whether Interakt sent the message successfully.

## 5. Login Test Flow

1. Open `/web/login`.
2. Confirm the WhatsApp form appears by default.
3. Enter a customer WhatsApp number.
4. Click `Send WhatsApp Code`.
5. Enter the OTP received in WhatsApp.
6. Confirm login succeeds.
7. If the customer is not approved for shop access, Odoo redirects them to `/my/account` for B2B approval.
8. Confirm `/web/login` shows **no** link to email/password login.
9. Open `/web/login/staff`.
10. Confirm email/password login appears.
11. Click `Log in with WhatsApp` to return to the WhatsApp login screen.

### Staff email login

The classic email + password form is not linked from anywhere and is not
reachable from `/web/login` by any query string. It lives on one unlisted URL:

```
/web/login/staff
```

Share that address only with the staff who need it. To move it, change
`PASSWORD_LOGIN_PATH` in `controllers/main.py` and the matching
`cc_password_login_path` in `views/login_templates.xml`, then upgrade the module.

Note this hides the form, it does not lock the door: `/web/login` still accepts a
POSTed email and password, so anyone who knows valid credentials and the standard
Odoo login endpoint can still sign in without visiting the hidden page.

## 6. Developer Test Command

Run the addon test suite:

```bash
../odoo/.venv19/bin/python ../odoo/odoo-bin \
  -d cc_textile_test \
  --addons-path=.,../odoo/addons,../enterprise \
  --http-port=8072 \
  --stop-after-init \
  -u cc_textile_whatsapp_login \
  --test-enable \
  --test-tags /cc_textile_whatsapp_login
```

Expected result:

```text
0 failed, 0 error(s)
```

## 7. Troubleshooting

`WhatsApp login is not enabled.`

- Enable WhatsApp Login in Website settings.

`Interakt API key is not configured.`

- Add the API key in Website settings.

`Could not send WhatsApp code. Please try again.`

- API key may be wrong.
- Template name may be wrong.
- Template may not be synced into Interakt.
- Template language may not match.
- Interakt account may not have API access.

`Invalid WhatsApp code.`

- Customer entered the wrong OTP.
- Customer requested a new OTP and is using the older one.

`This WhatsApp code is no longer valid.`

- OTP expired or was already used.

`Multiple accounts use this WhatsApp number.`

- Fix duplicate phone numbers on Odoo contacts/users before allowing WhatsApp login.

`This WhatsApp number is linked to an internal account. Use password login.`

- Admin/internal accounts intentionally cannot use WhatsApp OTP.

## 8. Operational Notes

- Do not share or hard-code the Interakt API key.
- Keep email/password login available for administrators.
- Use an Authentication template only for OTP login.
- Do not use marketing or utility templates for login OTPs.
- Delivery webhook status is only for audit. It does not prove the user entered the OTP.
