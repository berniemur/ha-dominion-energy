"""Constants for the Dominion Energy (Unofficial) integration."""

from datetime import timedelta

DOMAIN = "dominion_energy"

CONF_ACCESS_TOKEN = "access_token"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_ACCOUNT_NUMBER = "account_number"
CONF_METER_NUMBER = "meter_number"

# How often to check Dominion for new data. Their usage data is about a day
# behind, so checking more often than this gains nothing.
UPDATE_INTERVAL = timedelta(hours=6)

# History to load the first time the integration runs.
INITIAL_HISTORY_DAYS = 90

# Days to re-download on every update, so late-arriving data gets filled in.
REFETCH_DAYS = 3

# Size of each download request (days). Dominion sends usage as a spreadsheet.
FETCH_CHUNK_DAYS = 14

# Dominion access tokens last about 30 minutes and must be renewed before they
# expire, or Dominion rejects the renewal and a new sign-in is needed.
TOKEN_KEEPALIVE_INTERVAL = timedelta(minutes=20)
