#!/bin/sh
# Writes the settings of a real server to .env, with new random secrets. Run it once, in the folder of the platform.
set -eu
[ $# -eq 4 ] || { echo "Use: $0 iot.example.com operator@example.com age1... /srv/iot-backups
  1  the public name of this server
  2  who hears about problems of the platform
  3  the public key for backups (age-keygen prints it; keep the private key somewhere else)
  4  an existing folder for the backups" >&2; exit 2; }
[ ! -e .env ] || { echo ".env exists already. It holds the only copy of this server's secrets, so it is left alone." >&2; exit 1; }
case $3 in age1*) ;; *) echo "The third value must be a public key, which begins with age1." >&2; exit 2;; esac
[ -d "$4" ] || { echo "The folder $4 does not exist." >&2; exit 2; }
secret() { openssl rand -hex 32; }
umask 077
cat > .env.new <<END
COMPOSE_FILE=docker-compose.yml:compose.production.yml
ENVIRONMENT=production
SITE_HOST=$1
PUBLIC_URL=https://$1
OPERATOR_EMAIL=$2
PROXIES=1

# Secrets. Each backup holds an encrypted copy of this file. Changing DATA_KEY switches nobody's two-step sign-in off,
# but nobody who uses it could sign in any more, so leave it as it is.
POSTGRES_PASSWORD=$(secret)
JWT_SECRET=$(secret)
DATA_KEY=$(secret)
MQTT_PLATFORM_PASSWORD=$(secret)
MQTT_SIMULATOR_PASSWORD=$(secret)
MQTT_CHIRPSTACK_PASSWORD=$(secret)
CHIRPSTACK_DB_PASSWORD=$(secret)
CHIRPSTACK_SECRET=$(secret)
CHIRPSTACK_ADMIN_PASSWORD=$(secret)
DEMO_PASSWORD=

# Site collectors connect on port 8883 and MQTT devices on 8884.
COLLECTOR_HOST=$1
COLLECTOR_BIND=0.0.0.0
DEVICE_BIND=0.0.0.0

# Backups: every day at BACKUP_AT. The operator is told when none has succeeded for BACKUP_HOURS.
BACKUP_PUBLIC_KEY=$3
BACKUP_FOLDER=$4
BACKUP_AT=02:00
BACKUP_HOURS=30

# Raw messages are deleted after this many days, the readings taken from them stay. 0 keeps them for ever.
RAW_MESSAGE_DAYS=365

# Outgoing mail. Fill these in: invitations, alarms and warnings to the operator all go by email.
SMTP_HOST=
SMTP_PORT=587
SMTP_SECURITY=starttls
SMTP_USERNAME=
SMTP_PASSWORD=
MAIL_FROM=alerts@$1
END
mv .env.new .env
echo "Wrote .env. Fill in the mail server at its end, then: docker compose up -d --build"
