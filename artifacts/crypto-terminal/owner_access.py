"""Defense in depth: only the authenticated loopback gateway can render account UI."""
import hashlib
import hmac
import os

def allowed(headers):
    owner=headers.get("x-ajs-owner","")
    session=headers.get("x-ajs-session","")
    proof=headers.get("x-ajs-proof","")
    secret=os.environ.get("SESSION_SECRET","")
    if not all((owner,session,proof,secret)): return False
    expected=hmac.new(secret.encode(),f"{owner}:{session}".encode(),hashlib.sha256).hexdigest()
    return hmac.compare_digest(proof,expected)

def require_owner():
    import streamlit as st
    if not allowed(st.context.headers):
        st.error("Owner authentication required. Open the app through its owner sign-in page.")
        st.stop()
