"""Single source of truth for the app's user-visible display name + identity."""

APP_NAME = "orbit"

# Stable Windows AppUserModelID. Setting this at startup makes the Windows
# taskbar treat orbit as its own app — its own icon + its own grouping/pin —
# instead of lumping it under the generic python.exe that hosts it.
APP_ID = "orbit.desktop.app"
