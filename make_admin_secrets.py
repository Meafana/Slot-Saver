"""Generate a private admin username, a strong password and a one-time-code secret for the site admin.
Run it on YOUR computer:  python make_admin_secrets.py
Copy the three values into your host's environment variables (never into the code or GitHub), and save them in a password manager.
Nothing is stored or sent anywhere; run it again for new values (changing them signs the admin out everywhere)."""
import base64
import secrets
import string

import admin

ALPHABET = string.ascii_letters + string.digits + "-_.+="


def make():
    username = "ops-" + secrets.token_hex(4)
    while True:
        password = "".join(secrets.choice(ALPHABET) for _ in range(28))
        try:
            admin.validate_credentials(username, password)
            break
        except ValueError:
            continue
    return username, password, base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


if __name__ == "__main__":
    username, password, secret = make()
    print("Add these three environment variables on your host (Render: Environment tab):\n")
    print(f"  ADMIN_USERNAME    = {username}")
    print(f"  ADMIN_PASSWORD    = {password}")
    print(f"  ADMIN_TOTP_SECRET = {secret}\n")
    print("Then add the one-time-code to an authenticator app (Google Authenticator, Microsoft Authenticator, 1Password, ...):")
    print(f"  choose 'enter a setup key', account name 'Slot Saver', key = {secret}  (time based)")
    print(f"  or open this link on a device with the app: otpauth://totp/Slot%20Saver:{username}?secret={secret}&issuer=Slot%20Saver\n")
    print("Sign in at  https://<your-site>/admin  with the username, the password and the 6-digit code.")
    print("Keep these values private. Anyone who has them controls the admin account.")
