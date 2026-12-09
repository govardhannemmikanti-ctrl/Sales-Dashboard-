
import streamlit as st
from supabase import create_client

st.set_page_config(
    page_title="Flash Sales Dashboard",
    page_icon="📊",
    layout="wide"
)

st.title("📊 Flash Sales Restaurant Dashboard")
st.write("Secure Login")

# Supabase connection
supabase = create_client(
    st.secrets["supabase_url"],
    st.secrets["supabase_key"]
)

# Restore login session
if (
    "access_token" in st.session_state
    and "refresh_token" in st.session_state
):
    try:
        supabase.auth.set_session(
            st.session_state.access_token,
            st.session_state.refresh_token
        )
    except Exception:
        st.session_state.clear()

# Login screen
if "access_token" not in st.session_state:

    with st.form("login_form"):
        email = st.text_input("Email")
        password = st.text_input(
            "Password",
            type="password"
        )
        login = st.form_submit_button("Login")

    if login:
        try:
            result = supabase.auth.sign_in_with_password({
                "email": email,
                "password": password
            })

            st.session_state.access_token = (
                result.session.access_token
            )
            st.session_state.refresh_token = (
                result.session.refresh_token
            )
            st.session_state.user_id = result.user.id

            st.rerun()

        except Exception:
            st.error("Login failed. Check your email and password.")

    st.stop()

# Verify user profile
try:
    profile = (
        supabase.table("profiles")
        .select("*")
        .eq("id", st.session_state.user_id)
        .single()
        .execute()
    )

    user_profile = profile.data

    if not user_profile or not user_profile["active"]:
        st.error("Your account is inactive.")
        st.stop()

    role = user_profile["role"]

except Exception:
    st.error("User profile not found. Contact Admin.")
    st.stop()

    
# OUTLET-WISE APV SETTINGS

st.header("Outlet-wise APV Settings")

try:
    result = (
        supabase.table("restaurants")
        .select(
            "id,name,daily_apv_enabled,monthly_apv_enabled"
        )
        .order("name")
        .execute()
    )

    restaurants = result.data or []

    if role == "admin":
        for outlet in restaurants:
            st.subheader(outlet["name"])

            with st.form(f"apv_{outlet['id']}"):
                daily_on = st.checkbox(
                    "Daily APV ON",
                    value=outlet["daily_apv_enabled"]
                )

                monthly_on = st.checkbox(
                    "MTD APV ON",
                    value=outlet["monthly_apv_enabled"]
                )

                save = st.form_submit_button(
                    "Save " + outlet["name"]
                )

            if save:
                supabase.table("restaurants").update({
                    "daily_apv_enabled": daily_on,
                    "monthly_apv_enabled": monthly_on
                }).eq("id", outlet["id"]).execute()

                st.success(
                    outlet["name"] + " settings saved!"
                )
                st.rerun()

    else:
        for outlet in restaurants:
            st.write(
                outlet["name"],
                "| Daily APV:",
                "ON" if outlet["daily_apv_enabled"] else "OFF",
                "| MTD APV:",
                "ON" if outlet["monthly_apv_enabled"] else "OFF"
            )

except Exception as e:
    st.error("Unable to load outlet APV settings.")

    if role == "admin":
        with st.form("apv_settings_form"):
            new_daily = st.checkbox(
                "Daily APV ON/OFF",
                value=daily_apv
            )

            new_monthly = st.checkbox(
                "Monthly APV ON/OFF",
                value=monthly_apv
            )

            save_apv = st.form_submit_button(
                "Save APV Settings"
            )

        if save_apv:
            supabase.table("app_settings").update({
                "daily_apv_enabled": new_daily,
                "monthly_apv_enabled": new_monthly
            }).eq("id", 1).execute()

            st.success("APV settings saved!")
            st.rerun()

    else:
        st.write(
            "Daily APV:",
            "ON" if daily_apv else "OFF"
        )
        st.write(
            "Monthly APV:",
            "ON" if monthly_apv else "OFF"
        )

except Exception as e:
    st.error("Unable to load APV settings.")
                
st.success("Login successful!")
st.write("Role:", role)
st.write("Welcome:", user_profile["full_name"])

if st.button("Logout"):
    supabase.auth.sign_out()
    st.session_state.clear()
    st.rerun()
              
