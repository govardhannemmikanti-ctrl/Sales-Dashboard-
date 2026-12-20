import streamlit as st
from supabase import create_client
import requests
import re
from PIL import Image
from io import BytesIO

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
        login_type = st.radio("Login Type", ["Admin / Manager", "Eureka Restaurant Incharge"], horizontal=True)
        if login_type == "Admin / Manager":
            login_identity = st.text_input("Email")
        else:
            login_identity = st.text_input("Incharge Mobile Number")
        password = st.text_input("Password", type="password")
        login = st.form_submit_button("Login")

    if login:
        try:
            if login_type == "Eureka Restaurant Incharge":
                digits = re.sub(r"\D", "", login_identity)
                if len(digits) < 10:
                    st.error("Enter a valid mobile number.")
                    st.stop()
                auth_email = f"eureka.{digits}@eureka.flashsales.app"
            else:
                auth_email = login_identity.strip()
            result = supabase.auth.sign_in_with_password({
                "email": auth_email,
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

# Eureka incharge accounts are separate from the existing profiles table.
# An incharge must have an active admin-created assignment to enter this module.
try:
    incharge_check = (
        supabase.table("eureka_incharges")
        .select("id,restaurant_id,restaurant_name,mobile_number,active,auth_user_id")
        .eq("auth_user_id", st.session_state.user_id)
        .eq("active", True)
        .limit(1)
        .execute()
    )
    active_incharge = (incharge_check.data or [None])[0]
except Exception:
    active_incharge = None

if active_incharge:
    import pandas as pd
    from datetime import date, timedelta
    today_eureka = pd.Timestamp.now(tz="Asia/Kolkata").date()
    st.title("🍽️ Eureka Flash Sales — Restaurant Incharge")
    st.info(f"Logged in: {active_incharge['restaurant_name']} | {active_incharge['mobile_number']}")
    selected_day = st.date_input("Entry Date", value=today_eureka, max_value=today_eureka, min_value=today_eureka-timedelta(days=1))
    if selected_day < today_eureka - timedelta(days=1):
        st.error("This date is locked. Incharges can edit only today and yesterday.")
        st.stop()
    try:
        existing_row = (supabase.table("eureka_flash_sales").select("*").eq("sale_date", str(selected_day)).eq("restaurant_id", active_incharge["restaurant_id"]).limit(1).execute().data or [])
        current = existing_row[0] if existing_row else {}
        with st.form("incharge_eureka_entry"):
            amount = st.number_input("Daily Sales", min_value=0.0, value=float(current.get("sales_amount") or 0), step=100.0)
            pax = st.number_input("Daily PAX", min_value=0, value=int(current.get("pax") or 0), step=1)
            save_incharge = st.form_submit_button("Save My Outlet Entry")
        if save_incharge:
            supabase.table("eureka_flash_sales").upsert({"sale_date":str(selected_day),"restaurant_id":active_incharge["restaurant_id"],"sales_amount":amount,"pax":pax,"created_by":st.session_state.user_id,"updated_at":pd.Timestamp.now(tz="UTC").isoformat()},on_conflict="sale_date,restaurant_id").execute()
            st.success("Your outlet entry saved.")
            st.rerun()
        own_rows = supabase.table("eureka_flash_sales").select("sale_date,sales_amount,pax").eq("restaurant_id",active_incharge["restaurant_id"]).order("sale_date",desc=True).limit(100).execute().data or []
        own_df = pd.DataFrame(own_rows)
        if not own_df.empty:
            own_df["sale_date"] = pd.to_datetime(own_df["sale_date"]).dt.date
            month_start = today_eureka.replace(day=1)
            mtd_df = own_df[own_df["sale_date"].between(month_start,today_eureka)]
            mtd_sale = float(mtd_df["sales_amount"].sum())
            mtd_pax = int(mtd_df["pax"].sum())
            st.metric("MTD Sales", f"₹{mtd_sale:,.2f}")
            st.metric("MTD PAX", f"{mtd_pax:,}")
            st.metric("MTD APC", f"₹{mtd_sale/mtd_pax:,.2f}" if mtd_pax else "—")
            st.dataframe(own_df, use_container_width=True, hide_index=True)
    except Exception as e:
        st.error("Eureka incharge entry is not ready. Ask Admin to run the Eureka SQL setup.")
        st.caption(str(e))
    if st.button("Logout"):
        supabase.auth.sign_out()
        st.session_state.clear()
        st.rerun()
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


# ==========================================
# ADMIN CREATE NEW OUTLET
# ==========================================

if role == "admin":
    st.divider()
    st.subheader("➕ Create New Outlet")

    with st.form("create_new_outlet"):
        new_outlet_name = st.text_input(
            "New Outlet Name",
            placeholder="Example: Dark Rider"
        )
        new_outlet_code = st.text_input(
            "Outlet Short Code",
            placeholder="Example: DKR",
            max_chars=10,
            help="Enter a unique code used by the sales report OCR."
        )

        create_outlet = st.form_submit_button(
            "Create Outlet"
        )

    if create_outlet:
        outlet_name = new_outlet_name.strip()
        outlet_code = re.sub(r"[^A-Z0-9]", "", new_outlet_code.upper())

        if not outlet_name:
            st.error("Please enter an outlet name.")
        elif not outlet_code:
            st.error("Please enter an outlet short code.")
        elif len(outlet_code) > 10:
            st.error("Outlet short code must be 10 characters or fewer.")
        else:
            try:
                existing = supabase.table(
                    "restaurants"
                ).select("id,name,short_code").execute()

                duplicate_name = any(
                    r["name"].strip().casefold() == outlet_name.casefold()
                    for r in (existing.data or [])
                )
                duplicate_code = any(
                    str(r.get("short_code") or "").strip().upper() == outlet_code
                    for r in (existing.data or [])
                )

                if duplicate_name:
                    st.warning("This outlet name already exists.")
                elif duplicate_code:
                    st.warning("This outlet short code is already used. Enter a unique code.")
                else:
                    supabase.table("restaurants").insert({
                        "name": outlet_name,
                        "short_code": outlet_code,
                        "is_manager_login": False,
                        "apv_enabled": True,
                        "daily_apv_enabled": True,
                        "monthly_apv_enabled": True
                    }).execute()

                    st.success(
                        outlet_name + " created successfully!"
                    )
                    st.rerun()

            except Exception as e:
                st.error("Could not create outlet.")
                st.caption(str(e))

    def normalize_code_value(value):
        return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())

    # Assign or correct short codes for outlets that already exist.
    st.divider()
    st.subheader("🏷️ Manage Existing Outlet Short Codes")
    try:
        code_outlets_result = (
            supabase.table("restaurants")
            .select("id,name,short_code")
            .order("name")
            .execute()
        )
        code_outlets = code_outlets_result.data or []
        if code_outlets:
            outlet_labels = {
                f"{row['name']} (Current code: {row.get('short_code') or 'Not set'})": row
                for row in code_outlets
            }
            selected_label = st.selectbox(
                "Select outlet to assign or change its short code",
                list(outlet_labels.keys()),
                key="manage_outlet_code_select"
            )
            selected_code_outlet = outlet_labels[selected_label]
            with st.form("update_outlet_short_code_form"):
                updated_short_code = st.text_input(
                    "Outlet Short Code",
                    value=str(selected_code_outlet.get("short_code") or ""),
                    max_chars=10,
                    help="Use the same code printed in the daily sales report."
                )
                save_outlet_code = st.form_submit_button("Save Outlet Short Code")

            if save_outlet_code:
                normalized_code = re.sub(
                    r"[^A-Z0-9]", "", updated_short_code.upper()
                )
                if not normalized_code:
                    st.error("Please enter a short code.")
                else:
                    code_used = any(
                        row["id"] != selected_code_outlet["id"]
                        and normalize_code_value(row.get("short_code")) == normalized_code
                        for row in code_outlets
                    )
                    if code_used:
                        st.error("This short code is already assigned to another outlet.")
                    else:
                        supabase.table("restaurants").update({
                            "short_code": normalized_code
                        }).eq("id", selected_code_outlet["id"]).execute()
                        st.success(
                            f"Short code {normalized_code} saved for {selected_code_outlet['name']}."
                        )
                        st.rerun()
    except Exception as e:
        st.error("Could not load outlet short codes. Check that the restaurants.short_code column exists.")
        st.caption(str(e))


# ==========================================
# SALES ENTRY AND DAILY / MTD REPORTS
# ==========================================

import pandas as pd
import re
import requests
from datetime import date
from zoneinfo import ZoneInfo
from io import BytesIO

today_india = date.today()
try:
    today_india = pd.Timestamp.now(tz="Asia/Kolkata").date()
except Exception:
    pass

st.divider()
st.header("📊 Flash Sales Dashboard")

# Load restaurants
outlet_result = (
    supabase.table("restaurants")
    .select("id,name,short_code,daily_apv_enabled,monthly_apv_enabled")
    .order("name")
    .execute()
)
outlet_rows = outlet_result.data or []

outlet_names = [r["name"] for r in outlet_rows]
outlet_ids = {r["name"]: r["id"] for r in outlet_rows}

# SALES ENTRY + ADMIN-ONLY BULK OCR
# ==========================================

# OCR uses the short_code saved against each restaurant in Supabase.
def normalize_outlet_code(value):
    cleaned = str(value or "").strip().upper()
    cleaned = cleaned.translate(str.maketrans({
        "С": "C", "А": "A", "З": "3", "О": "O", "І": "I"
    }))
    return re.sub(r"[^A-Z0-9]", "", cleaned)

outlet_code_to_row = {
    normalize_outlet_code(row.get("short_code")): row
    for row in outlet_rows
    if normalize_outlet_code(row.get("short_code"))
}
registered_outlet_codes = set(outlet_code_to_row.keys())

# Keep the existing manual entry available to Admin and Managers.
if role in ["admin", "manager"]:
    if role == "admin":
        st.subheader("📷 Upload Sales Image (Automatic OCR)")
        st.caption(
            "Upload a clear JPG or PNG sales report. Check every outlet and "
            "amount below, then save all matched outlets with one button."
        )

        uploaded_sales_image = st.file_uploader(
            "Choose Sales Report Image",
            type=["jpg", "jpeg", "png"],
            key="sales_image_ocr"
        )

        if st.button(
            "🔍 Read Sales Amount from Image",
            disabled=uploaded_sales_image is None,
            key="run_sales_ocr"
        ):
            ocr_api_key = st.secrets.get("ocr_space_api_key", "")

            if not ocr_api_key:
                st.error(
                    "OCR API key is missing. Add ocr_space_api_key "
                    "in Streamlit Secrets."
                )
            else:
                try:
                    with st.spinner("Reading the sales image..."):
                        image = Image.open(
                            BytesIO(uploaded_sales_image.getvalue())
                        ).convert("RGB")
                        image.thumbnail((1600, 1600))
                        compressed_image = BytesIO()
                        image.save(
                            compressed_image,
                            format="JPEG",
                            quality=75,
                            optimize=True
                        )
                        compressed_image.seek(0)

                        ocr_response = requests.post(
                            "https://api.ocr.space/parse/image",
                            headers={"apikey": ocr_api_key},
                            data={
                                "language": "eng",
                                "isOverlayRequired": "false",
                                "OCREngine": "2"
                            },
                            files={
                                "file": (
                                    "sales_report.jpg",
                                    compressed_image.getvalue(),
                                    "image/jpeg"
                                )
                            },
                            timeout=90
                        )

                    ocr_response.raise_for_status()
                    ocr_data = ocr_response.json()

                    if ocr_data.get("IsErroredOnProcessing"):
                        st.error("OCR could not read this image. Try a clearer photo.")
                        st.caption(str(ocr_data.get("ErrorMessage", "Unknown OCR error")))
                    else:
                        parsed_results = ocr_data.get("ParsedResults") or []
                        extracted_text = "\n".join(
                            item.get("ParsedText", "") for item in parsed_results
                        ).strip()

                        if not extracted_text:
                            st.error("No readable text found. Please try another image.")
                        else:
                            st.session_state["sales_ocr_text"] = extracted_text

                            # Correct common OCR substitutions in outlet codes.
                            code_lines = []
                            for raw_line in extracted_text.splitlines():
                                cleaned = raw_line.strip().upper()
                                cleaned = cleaned.translate(str.maketrans({
                                    "С": "C", "А": "A", "З": "3",
                                    "О": "O", "І": "I"
                                }))
                                cleaned = re.sub(r"[^A-Z0-9]", "", cleaned)
                                cleaned = normalize_outlet_code(cleaned)
                                if (
                                    cleaned in registered_outlet_codes
                                    or re.fullmatch(r"[A-Z]{1,3}[0-9]{0,3}", cleaned)
                                ) and cleaned not in {"INR", "VAL", "TOT", "TOTAL"}:
                                    code_lines.append(cleaned)

                            # Parse amount-only lines; a multi-dot OCR number such
                            # as 471.517.94 is normalized to 471517.94.
                            amount_values = []
                            amount_pattern = re.compile(r"^\s*([0-9][0-9,.]*)\s*$")
                            for raw_line in extracted_text.splitlines():
                                line = raw_line.strip()
                                match = amount_pattern.fullmatch(line)
                                if not match:
                                    continue
                                raw_amount = match.group(1).replace(",", "")
                                if raw_amount.count(".") > 1:
                                    pieces = raw_amount.split(".")
                                    raw_amount = "".join(pieces[:-1]) + "." + pieces[-1]
                                try:
                                    amount = round(float(raw_amount), 2)
                                    if amount > 0:
                                        amount_values.append(amount)
                                except ValueError:
                                    continue

                            # A report total often follows all outlet amounts.
                            # Pair only one amount per detected code, so the
                            # grand-total line cannot become an outlet sale.
                            if len(amount_values) < len(code_lines):
                                st.error(
                                    "OCR found fewer amounts than outlet codes. "
                                    "Please upload a clearer image; nothing was saved."
                                )
                                st.session_state.pop("sales_ocr_rows", None)
                            elif not code_lines:
                                st.error("No recognized outlet codes were found. Nothing was saved.")
                                st.session_state.pop("sales_ocr_rows", None)
                            else:
                                rows_for_review = []
                                for code, amount in zip(code_lines, amount_values):
                                    matched_outlet = outlet_code_to_row.get(code)
                                    rows_for_review.append({
                                        "Code": code,
                                        "Outlet": (
                                            matched_outlet["name"]
                                            if matched_outlet else ""
                                        ),
                                        "Sales Amount (₹)": amount
                                    })

                                st.session_state["sales_ocr_rows"] = rows_for_review
                                st.session_state["sales_ocr_date"] = today_india
                                st.success(
                                    f"Detected {len(rows_for_review)} outlet rows. "
                                    "Review the table before saving."
                                )

                except requests.RequestException as e:
                    st.error("Could not connect to the OCR service. Please try again.")
                    st.caption(str(e))
                except Exception as e:
                    st.error("Image reading failed.")
                    st.caption(str(e))

        if st.session_state.get("sales_ocr_text"):
            with st.expander("View text read from image"):
                st.text(st.session_state["sales_ocr_text"])

        # Admin can correct outlet matching and amounts before the single save.
        if st.session_state.get("sales_ocr_rows"):
            st.subheader("✅ Verify Outlet-wise OCR Amounts")
            ocr_sales_date = st.date_input(
                "Sales Date for All OCR Entries",
                value=st.session_state.get("sales_ocr_date", today_india),
                key="sales_ocr_date_picker"
            )
            editable_ocr_df = pd.DataFrame(st.session_state["sales_ocr_rows"])
            edited_ocr_df = st.data_editor(
                editable_ocr_df,
                use_container_width=True,
                hide_index=True,
                num_rows="fixed",
                key="sales_ocr_editor",
                column_config={
                    "Code": st.column_config.TextColumn("Outlet Code", disabled=True),
                    "Outlet": st.column_config.SelectboxColumn(
                        "Matched Outlet",
                        options=outlet_names,
                        required=True
                    ),
                    "Sales Amount (₹)": st.column_config.NumberColumn(
                        "Sales Amount (₹)",
                        min_value=0.01,
                        step=0.01,
                        format="%.2f",
                        required=True
                    )
                }
            )
            ocr_total = float(
                pd.to_numeric(
                    edited_ocr_df["Sales Amount (₹)"], errors="coerce"
                ).fillna(0).sum()
            )
            st.metric("OCR Sales Grand Total", "₹{:,.2f}".format(ocr_total))

            if st.button("💾 Save All Sales", key="save_all_ocr_sales"):
                try:
                    if edited_ocr_df.empty:
                        st.error("There are no OCR rows to save.")
                    elif edited_ocr_df["Outlet"].isna().any() or (
                        edited_ocr_df["Outlet"].astype(str).str.strip() == ""
                    ).any():
                        st.error("Select a valid outlet for every OCR row before saving.")
                    elif edited_ocr_df["Outlet"].duplicated().any():
                        st.error(
                            "The same outlet is selected more than once. "
                            "Correct the outlet selections before saving."
                        )
                    elif (
                        pd.to_numeric(
                            edited_ocr_df["Sales Amount (₹)"], errors="coerce"
                        ).isna().any()
                        or (edited_ocr_df["Sales Amount (₹)"].astype(float) <= 0).any()
                    ):
                        st.error("Every sales amount must be greater than zero.")
                    else:
                        id_by_name = {row["name"]: row["id"] for row in outlet_rows}
                        bulk_records = []
                        for _, edited_row in edited_ocr_df.iterrows():
                            outlet_name = str(edited_row["Outlet"])
                            if outlet_name not in id_by_name:
                                raise ValueError(
                                    f"Outlet not found in the current outlet list: {outlet_name}"
                                )
                            bulk_records.append({
                                "sale_date": str(ocr_sales_date),
                                "restaurant_id": id_by_name[outlet_name],
                                "amount": round(float(edited_row["Sales Amount (₹)" ]), 2),
                                "created_by": st.session_state["user_id"]
                            })

                        # Upsert uses the same restaurant_id + sale_date key
                        # already used by Admin's manual sales entry.
                        with st.spinner("Saving all outlet sales..."):
                            supabase.table("sales").upsert(
                                bulk_records,
                                on_conflict="restaurant_id,sale_date"
                            ).execute()

                        st.success(
                            f"Successfully saved {len(bulk_records)} outlet sales. "
                            f"Grand total: ₹{sum(x['amount'] for x in bulk_records):,.2f}"
                        )
                        st.session_state.pop("sales_ocr_rows", None)
                        st.session_state.pop("sales_ocr_text", None)
                        st.session_state.pop("sales_ocr_date", None)
                        st.rerun()

                except Exception as e:
                    st.error("Could not save all OCR sales. No success was reported.")
                    st.caption(str(e))

    st.subheader("📝 Daily Sales Entry")
    with st.form("sales_entry_form"):
        if role == "admin":
            entry_date = st.date_input("Sales Date", value=today_india)
            selected_outlet = st.selectbox("Select Outlet", outlet_names)
        else:
            entry_date = today_india
            st.write("Sales Date:", entry_date)
            manager_restaurant_id = user_profile.get("restaurant_id")
            manager_outlet = next(
                (row for row in outlet_rows
                 if str(row["id"]) == str(manager_restaurant_id)),
                None
            )
            if not manager_outlet:
                st.error("Your assigned outlet was not found. Contact Admin.")
                st.stop()
            selected_outlet = st.selectbox(
                "Assigned Outlet", [manager_outlet["name"]]
            )

        sale_amount = st.number_input(
            "Sales Amount (₹)",
            min_value=0.0,
            step=100.0,
            value=0.0,
            key="manual_sale_amount"
        )
        submit_sale = st.form_submit_button("Save Sales")

    if submit_sale:
        if not selected_outlet:
            st.error("Please select an outlet.")
        elif sale_amount <= 0:
            st.error("Please enter a sales amount greater than zero.")
        elif role == "manager" and entry_date != today_india:
            st.error("Managers can enter only today's sales.")
        else:
            sale_record = {
                "sale_date": str(entry_date),
                "restaurant_id": outlet_ids[selected_outlet],
                "amount": float(sale_amount),
                "created_by": st.session_state["user_id"]
            }
            try:
                if role == "admin":
                    supabase.table("sales").upsert(
                        sale_record,
                        on_conflict="restaurant_id,sale_date"
                    ).execute()
                else:
                    supabase.table("sales").insert(sale_record).execute()
                st.success("Sales saved successfully!")
                st.rerun()
            except Exception as e:
                st.error(
                    "Could not save sales. This outlet may already have "
                    "an entry for this date."
                )
                st.caption(str(e))

# ADMIN DAILY GUEST COUNT
if role == "admin":
    st.subheader("👥 Daily Guest Count")

    with st.form("guest_count_form"):
        guest_date = st.date_input(
            "Guest Count Date", value=today_india, key="guest_date"
        )
        guest_count = st.number_input(
            "Total Guests (All Outlets)",
            min_value=0,
            step=1
        )
        save_guests = st.form_submit_button("Save Guest Count")

    if save_guests:
        try:
            supabase.table("daily_guests").upsert({
                "sale_date": str(guest_date),
                "guest_count": int(guest_count)
            }, on_conflict="sale_date").execute()
            st.success("Guest count saved!")
            st.rerun()
        except Exception as e:
            st.error(f"Guest count error: {e}")

# LOAD SALES AND GUEST DATA
sales_result = supabase.table("sales").select("*").execute()
sales_records = sales_result.data or []

sales_df = pd.DataFrame(
    sales_records,
    columns=["sale_date", "restaurant_id", "amount"]
)

if not sales_df.empty:
    sales_df["sale_date"] = pd.to_datetime(
        sales_df["sale_date"]
    ).dt.date
    sales_df["amount"] = pd.to_numeric(
        sales_df["amount"], errors="coerce"
    ).fillna(0)

guest_result = supabase.table("daily_guests").select("*").execute()
guest_records = guest_result.data or []
guest_df = pd.DataFrame(guest_records)

if not guest_df.empty:
    guest_df["sale_date"] = pd.to_datetime(
        guest_df["sale_date"]
    ).dt.date

# REPORT DATE
st.divider()
st.subheader("📅 Sales Reports")

report_date = st.date_input(
    "Select Report Date",
    value=today_india,
    key="report_date"
)

month_start = report_date.replace(day=1)

# DAILY DATA
if not sales_df.empty:
    daily_df = sales_df[
        sales_df["sale_date"] == report_date
    ]
else:
    daily_df = pd.DataFrame(
        columns=["sale_date", "restaurant_id", "amount"]
    )

# MTD DATA: FIRST DAY OF MONTH THROUGH SELECTED DATE
if not sales_df.empty:
    mtd_df = sales_df[
        (sales_df["sale_date"] >= month_start) &
        (sales_df["sale_date"] <= report_date)
    ]
else:
    mtd_df = pd.DataFrame(
        columns=["sale_date", "restaurant_id", "amount"]
    )

# GUEST COUNTS
daily_guests = 0
mtd_guests = 0

if not guest_df.empty:
    daily_guest_rows = guest_df[
        guest_df["sale_date"] == report_date
    ]
    mtd_guest_rows = guest_df[
        (guest_df["sale_date"] >= month_start) &
        (guest_df["sale_date"] <= report_date)
    ]

    if not daily_guest_rows.empty:
        daily_guests = int(
            daily_guest_rows["guest_count"].sum()
        )

    if not mtd_guest_rows.empty:
        mtd_guests = int(
            mtd_guest_rows["guest_count"].sum()
        )

# OUTLET-WISE REPORT
report_rows = []

for outlet in outlet_rows:
    outlet_id = outlet["id"]

    daily_sale = daily_df[
        daily_df["restaurant_id"] == outlet_id
    ]["amount"].sum()

    mtd_sale = mtd_df[
        mtd_df["restaurant_id"] == outlet_id
    ]["amount"].sum()

    daily_apv = (
        daily_sale / daily_guests
        if daily_guests > 0 else None
    )

    mtd_apv = (
        mtd_sale / mtd_guests
        if mtd_guests > 0 else None
    )

    report_rows.append({
        "Outlet": outlet["name"],
        "Daily Sales (₹)": round(float(daily_sale), 2),
        "Daily APV": (
            round(daily_apv, 2)
            if outlet["daily_apv_enabled"] and daily_apv is not None
            else "N/A"
        ),
        "MTD Sales (₹)": round(float(mtd_sale), 2),
        "MTD APV": (
            round(mtd_apv, 2)
            if outlet["monthly_apv_enabled"] and mtd_apv is not None
            else "N/A"
        )
    })

report_df = pd.DataFrame(report_rows)

daily_total = float(daily_df["amount"].sum())
mtd_total = float(mtd_df["amount"].sum())

st.subheader("📆 Daily Sales")
st.write("Report Date:", report_date)
st.write("Total Daily Sales: ₹{:,.2f}".format(daily_total))
st.write("Total Guests:", daily_guests)
st.write(
    "Overall Daily APV: ₹{:,.2f}".format(
        daily_total / daily_guests if daily_guests else 0
    )
)
st.dataframe(report_df[[
    "Outlet", "Daily Sales (₹)", "Daily APV"
]], use_container_width=True, hide_index=True)

st.divider()
st.subheader("📅 Monthly-to-Date Sales")
st.write(
    "Period:",
    month_start.strftime("%d-%m-%Y"),
    "to",
    report_date.strftime("%d-%m-%Y")
)
st.write("Total MTD Sales: ₹{:,.2f}".format(mtd_total))
st.write("MTD Guests:", mtd_guests)
st.write(
    "Overall MTD APV: ₹{:,.2f}".format(
        mtd_total / mtd_guests if mtd_guests else 0
    )
)
st.dataframe(report_df[[
    "Outlet", "MTD Sales (₹)", "MTD APV"
]], use_container_width=True, hide_index=True)

# DOWNLOAD REPORTS: ADMIN AND MANAGER ONLY
if role in ["admin", "manager"]:
    st.subheader("📥 Download Reports")

    excel_buffer = BytesIO()

    with pd.ExcelWriter(excel_buffer, engine="openpyxl") as writer:
        report_df.to_excel(
            writer, sheet_name="Outlet Report", index=False
        )
        daily_df.to_excel(
            writer, sheet_name="Daily Sales Data", index=False
        )
        mtd_df.to_excel(
            writer, sheet_name="MTD Sales Data", index=False
        )

    st.download_button(
        "Download Excel Report",
        data=excel_buffer.getvalue(),
        file_name=f"Flash_Sales_{report_date}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    

# ==========================================
# ADMIN-ONLY HISTORICAL EXCEL IMPORT
# NO AUTOMATIC OUTLET CREATION
# ==========================================

if role == "admin":
    st.divider()
    st.header("📤 Historical Excel Sales Import")

    uploaded_excel = st.file_uploader(
        "Upload Flash Sales Excel Workbook",
        type=["xlsx"],
        key="historical_excel_upload"
    )

    if uploaded_excel is not None:
        if st.button("Import Historical Sales", key="import_history"):

            try:
                file_bytes = uploaded_excel.getvalue()

                excel_file = pd.ExcelFile(BytesIO(file_bytes))

                sheet_name = next(
                    (
                        s for s in excel_file.sheet_names
                        if s.strip().lower() == "daily sales"
                    ),
                    None
                )

                if sheet_name is None:
                    st.error("Daily Sales sheet not found.")
                    st.stop()

                excel_df = pd.read_excel(
                    BytesIO(file_bytes),
                    sheet_name=sheet_name,
                    header=None
                )

                # Excel code to existing Supabase outlet name
                outlet_mapping = {
                    "AMC": "AIRPORT",
                    "ASH": "UTSAH",
                    "BAK": "PRINCE STREET ICECREAM",
                    "BH2": "BAHUBALI CAFE",
                    "BSF": "BSF",
                    "BUS": "FUNDU CAFE",
                    "CAV": "KRIPALU CAFE",
                    "CA3": "CNO-3",
                    "CN1": "CNO-1",
                    "CN2": "CNO-2",
                    "CN3": "CNO-3",
                    "CN5": "CNO-5",
                    "CN6": "CNO-6",
                    "EV1": "EVENTS",
                    "FUN": "FUNDUSTAN",
                    "JAP": "JAPANESE CAFE",
                    "NPA": "BAKES&BITES",
                    "PRI": "PRINCE STREET COOL JUNCTION",
                    "SHO": "SHOOTINGS",
                    "SHS": "SAHAS TOP",
                    "SOD": "ECOZONE CAFE"
                }

                # Normalize names for matching
                def normalize_name(name):
                    return "".join(
                        str(name).casefold().split()
                    ).replace("&", "and").replace("-", "")

                # Load existing Supabase outlets
                db_outlets = supabase.table(
                    "restaurants"
                ).select("id,name").execute().data or []

                outlet_map = {
                    normalize_name(r["name"]): r["id"]
                    for r in db_outlets
                }

                sales_to_import = {}
                guests_to_import = {}
                missing_outlets = set()
                current_date = None

                for _, row in excel_df.iterrows():

                    if len(row) < 3:
                        continue

                    date_value = row.iloc[0]

                    if pd.notna(date_value):
                        parsed_date = pd.to_datetime(
                            date_value,
                            errors="coerce",
                            dayfirst=False
                        )

                        if pd.notna(parsed_date):
                            current_date = parsed_date.date()

                    if current_date is None:
                        continue

                    outlet_value = row.iloc[1]
                    amount_value = row.iloc[2]

                    if pd.isna(outlet_value) or pd.isna(amount_value):
                        continue

                    excel_name = str(outlet_value).strip()
                    excel_code = excel_name.upper()

                    # Ignore unwanted rows
                    if excel_code in ["TOTAL", "DARK RIDER"]:
                        continue

                    amount_text = str(amount_value).replace(
                        ",", ""
                    ).strip()

                    try:
                        amount = float(amount_text)
                    except ValueError:
                        continue

                    # Guest count
                    if excel_code == "GUEST COUNT":
                        guests_to_import[str(current_date)] = {
                            "sale_date": str(current_date),
                            "guest_count": int(amount)
                        }
                        continue

                    # Apply code mapping
                    final_name = outlet_mapping.get(
                        excel_code, excel_name
                    )

                    normalized = normalize_name(final_name)

                    # Never create missing outlets automatically
                    if normalized not in outlet_map:
                        missing_outlets.add(final_name)
                        continue

                    outlet_id = outlet_map[normalized]

                    sales_to_import[
                        (str(current_date), outlet_id)
                    ] = {
                        "sale_date": str(current_date),
                        "restaurant_id": outlet_id,
                        "amount": amount,
                        "created_by": st.session_state["user_id"]
                    }

                # Stop before importing anything if outlets are missing
                if missing_outlets:
                    st.error(
                        "These outlets are missing in Supabase. "
                        "Please ask Admin to create them first."
                    )

                    for missing in sorted(missing_outlets):
                        st.write("•", missing)

                    st.warning(
                        "No sales or guest counts were imported. "
                        "Add the missing outlets in Supabase, "
                        "then upload the workbook again."
                    )

                    st.stop()

                # Import sales in batches
                sales_records = list(sales_to_import.values())

                for start in range(0, len(sales_records), 200):
                    batch = sales_records[start:start + 200]

                    supabase.table("sales").upsert(
                        batch,
                        on_conflict="restaurant_id,sale_date"
                    ).execute()

                # Import guest counts
                guest_records = list(guests_to_import.values())

                for start in range(0, len(guest_records), 200):
                    batch = guest_records[start:start + 200]

                    supabase.table("daily_guests").upsert(
                        batch,
                        on_conflict="sale_date"
                    ).execute()

                st.success(
                    "Historical import successful! "
                    + str(len(sales_records))
                    + " sales records and "
                    + str(len(guest_records))
                    + " guest-count records saved."
                )

                st.rerun()

            except Exception as e:
                st.error("Excel import failed.")
                st.caption(str(e))



# ============================================================
# EUREKA FLASH SALES — SEPARATE TABLES; OLD FLASH SALES UNCHANGED
# ============================================================
if role == "admin":
    st.divider()
    st.header("🍽️ Eureka Daily Flash Sale & Lunch % Report")

    st.subheader("🏷️ Eureka Restaurant Master")
    st.caption("These names belong only to Eureka. They are not connected to the old outlet master.")
    try:
        with st.form("eureka_add_restaurant"):
            new_eureka_short_name = st.text_input(
                "Restaurant Short Name (OCR Code)",
                placeholder="Example: DIL",
                max_chars=12
            )
            new_eureka_restaurant = st.text_input(
                "Restaurant Full Name",
                placeholder="Example: DILSE"
            )
            add_eureka_restaurant = st.form_submit_button("Add Eureka Restaurant")
        if add_eureka_restaurant:
            clean_short = re.sub(r"[^A-Z0-9]", "", new_eureka_short_name.upper())
            clean_name = new_eureka_restaurant.strip()
            if not clean_short or not clean_name:
                st.error("Enter both restaurant short name and full name.")
            else:
                current_master = supabase.table("eureka_restaurants").select("id,short_name,name").execute().data or []
                duplicate_short = any(str(x.get("short_name") or "").upper() == clean_short for x in current_master)
                duplicate_name = any(str(x.get("name") or "").strip().casefold() == clean_name.casefold() for x in current_master)
                if duplicate_short:
                    st.error("This Eureka short name is already used. Enter a unique code.")
                elif duplicate_name:
                    st.error("This Eureka restaurant name already exists.")
                else:
                    supabase.table("eureka_restaurants").insert({"short_name": clean_short, "name": clean_name, "active": True}).execute()
                    st.success(f"{clean_short} — {clean_name} added to Eureka Restaurant Master.")
                    st.rerun()

        master_rows = supabase.table("eureka_restaurants").select("id,short_name,name,active").order("name").execute().data or []
        if master_rows:
            st.dataframe(pd.DataFrame(master_rows), use_container_width=True, hide_index=True)
            master_options = {f"{x['name']} — {'Active' if x['active'] else 'Disabled'}": x for x in master_rows}
            master_label = st.selectbox("Select Eureka restaurant to change status", list(master_options.keys()), key="eureka_restaurant_status")
            selected_master = master_options[master_label]
            with st.form("eureka_update_short_name_form"):
                revised_short_name = st.text_input(
                    "Assign / Update Restaurant Short Name",
                    value=str(selected_master.get("short_name") or ""),
                    max_chars=12,
                    help="This exact code is used only by Eureka OCR."
                )
                save_eureka_short_name = st.form_submit_button("Save Eureka Short Name")
            if save_eureka_short_name:
                normalized_short = re.sub(r"[^A-Z0-9]", "", revised_short_name.upper())
                if not normalized_short:
                    st.error("Enter a short name before saving.")
                else:
                    duplicate = any(
                        x["id"] != selected_master["id"]
                        and str(x.get("short_name") or "").upper() == normalized_short
                        for x in master_rows
                    )
                    if duplicate:
                        st.error("This Eureka short name is already assigned to another restaurant.")
                    else:
                        supabase.table("eureka_restaurants").update({"short_name": normalized_short}).eq("id", selected_master["id"]).execute()
                        st.success(f"Short name {normalized_short} saved for {selected_master['name']}.")
                        st.rerun()
            if selected_master["active"]:
                if st.button("Disable Eureka Restaurant", key="eureka_disable_restaurant"):
                    supabase.table("eureka_restaurants").update({"active": False}).eq("id", selected_master["id"]).execute()
                    st.success("Eureka restaurant disabled.")
                    st.rerun()
            else:
                if st.button("Enable Eureka Restaurant", key="eureka_enable_restaurant"):
                    supabase.table("eureka_restaurants").update({"active": True}).eq("id", selected_master["id"]).execute()
                    st.success("Eureka restaurant enabled.")
                    st.rerun()
        else:
            st.info("No Eureka restaurant names created yet. Add the names above.")
    except Exception as e:
        st.error("Eureka Restaurant Master is not ready. Run the updated Eureka SQL setup.")
        st.caption(str(e))

    st.subheader("🔐 Restaurant Incharge Access Management")
    st.caption("Create an incharge with mobile number, password and one assigned restaurant. Access is revoked by disabling the account.")
    service_key = st.secrets.get("supabase_service_role_key", "")
    admin_client = None
    if service_key:
        try:
            admin_client = create_client(st.secrets["supabase_url"], service_key)
        except Exception as e:
            st.error("Could not initialize the secure Supabase admin client.")
            st.caption(str(e))
    else:
        st.warning("Add supabase_service_role_key to Streamlit Secrets before creating incharge accounts. Keep this key secret; never use the anon key here.")

    try:
        eureka_restaurants = supabase.table("eureka_restaurants").select("id,short_name,name,active").eq("active", True).order("name").execute().data or []
        restaurant_options = {r["name"]: r for r in eureka_restaurants}
        if not restaurant_options:
            st.info("Add at least one active Eureka restaurant in the Restaurant Master above before creating an incharge login.")
            create_incharge = False
            selected_restaurant_label = None
            incharge_mobile = ""
            incharge_password = ""
        else:
            with st.form("eureka_create_incharge"):
                selected_restaurant_label = st.selectbox("Restaurant Name", list(restaurant_options.keys()))
                incharge_mobile = st.text_input("Incharge Mobile Number", max_chars=15)
                incharge_password = st.text_input("Incharge Password", type="password")
                create_incharge = st.form_submit_button("Create / Update Incharge Login")
        if create_incharge:
            if not admin_client:
                st.error("Service role key is required to create secure login accounts.")
            else:
                digits = re.sub(r"\D", "", incharge_mobile)
                if len(digits) < 10 or len(incharge_password) < 8:
                    st.error("Enter a valid mobile number and a password of at least 8 characters.")
                else:
                    auth_email = f"eureka.{digits}@eureka.flashsales.app"
                    chosen = restaurant_options[selected_restaurant_label]
                    existing = supabase.table("eureka_incharges").select("id,auth_user_id").eq("mobile_number", digits).limit(1).execute().data or []
                    if existing:
                        auth_user_id = existing[0]["auth_user_id"]
                        admin_client.auth.admin.update_user_by_id(auth_user_id, {"password": incharge_password, "email": auth_email})
                        supabase.table("eureka_incharges").update({"restaurant_id":chosen["id"],"restaurant_name":chosen["name"],"mobile_number":digits,"active":True}).eq("id",existing[0]["id"]).execute()
                    else:
                        created_user = admin_client.auth.admin.create_user({"email":auth_email,"password":incharge_password,"email_confirm":True,"user_metadata":{"account_type":"eureka_incharge","mobile_number":digits}})
                        auth_user_id = created_user.user.id
                        supabase.table("eureka_incharges").insert({"auth_user_id":auth_user_id,"restaurant_id":chosen["id"],"restaurant_name":chosen["name"],"mobile_number":digits,"active":True}).execute()
                    st.success("Incharge login created/updated successfully.")
                    st.rerun()

        current_incharges = supabase.table("eureka_incharges").select("id,restaurant_name,mobile_number,active").order("restaurant_name").execute().data or []
        if current_incharges:
            st.dataframe(pd.DataFrame(current_incharges), use_container_width=True, hide_index=True)
            incharge_labels = {f"{x['restaurant_name']} — {x['mobile_number']}":x for x in current_incharges}
            chosen_incharge_label = st.selectbox("Select Incharge to change access", list(incharge_labels.keys()), key="eureka_disable_select")
            chosen_incharge = incharge_labels[chosen_incharge_label]
            if st.button("Disable Incharge Access", type="secondary"):
                supabase.table("eureka_incharges").update({"active":False}).eq("id",chosen_incharge["id"]).execute()
                st.success("Incharge access disabled.")
                st.rerun()
            if st.button("Enable Incharge Access"):
                supabase.table("eureka_incharges").update({"active":True}).eq("id",chosen_incharge["id"]).execute()
                st.success("Incharge access enabled.")
                st.rerun()
    except Exception as e:
        st.error("Incharge management tables are not set up yet. Run the supplied Eureka SQL setup first.")
        st.caption(str(e))

    st.divider()
    st.subheader("📝 Daily Eureka Report Entry")
    try:
        eureka_outlets = supabase.table("eureka_restaurants").select("id,short_name,name,active").eq("active", True).order("name").execute().data or []
        if not eureka_outlets:
            st.warning("First add Eureka restaurant names in the Eureka Restaurant Master above.")
        else:
            eureka_date = st.date_input("Eureka Report Date", value=today_india, key="eureka_report_date")
            visitor_current = supabase.table("eureka_daily_summary").select("*").eq("sale_date",str(eureka_date)).limit(1).execute().data or []
            summary_current = visitor_current[0] if visitor_current else {}
            visitor_count = st.number_input("Daily Visitor Count", min_value=0, value=int(summary_current.get("visitor_count") or 0), step=1)
            plaza_sales = st.number_input("PLAZA Sales (Manual)", min_value=0.0, value=float(summary_current.get("plaza_sales") or 0), step=100.0)
            mobile_sales = st.number_input("MOBILE CANTEEN Sales (Manual)", min_value=0.0, value=float(summary_current.get("mobile_canteen_sales") or 0), step=100.0)
            video_feedback = st.number_input("VIDEO FEEDBACK", min_value=0, value=int(summary_current.get("video_feedback") or 0), step=1)
            repup_feedback = st.number_input("REPUP FEEDBACK", min_value=0, value=int(summary_current.get("repup_feedback") or 0), step=1)
            prepared_by = st.text_input("Prepared By", value=summary_current.get("prepared_by") or "Team Eureka")

            st.markdown("**Outlet-wise Lunch Sales and PAX**")
            outlet_labels = [x["name"] for x in eureka_outlets]
            outlet_by_label = dict(zip(outlet_labels,eureka_outlets))
            # ADMIN-ONLY EUREKA OCR. Uses eureka_restaurants.short_name only.
            eureka_image = st.file_uploader(
                "Upload Eureka Daily Report Image (JPG/PNG)",
                type=["jpg", "jpeg", "png"],
                key="eureka_ocr_upload"
            )
            if st.button(
                "🔍 Read Eureka Sale & PAX from Image",
                disabled=eureka_image is None,
                key="eureka_run_ocr"
            ):
                api_key = st.secrets.get("ocr_space_api_key", "")
                if not api_key:
                    st.error("Add ocr_space_api_key to Streamlit Secrets to use Eureka OCR.")
                else:
                    try:
                        with st.spinner("Reading Eureka report image..."):
                            img = Image.open(BytesIO(eureka_image.getvalue())).convert("RGB")
                            img.thumbnail((1800, 1800))
                            buff = BytesIO()
                            img.save(buff, format="JPEG", quality=82, optimize=True)
                            response = requests.post(
                                "https://api.ocr.space/parse/image",
                                headers={"apikey": api_key},
                                data={"language": "eng", "isOverlayRequired": "false", "OCREngine": "2"},
                                files={"file": ("eureka_report.jpg", buff.getvalue(), "image/jpeg")},
                                timeout=90
                            )
                        response.raise_for_status()
                        payload = response.json()
                        if payload.get("IsErroredOnProcessing"):
                            st.error("Eureka OCR could not read this image.")
                            st.caption(str(payload.get("ErrorMessage", "Unknown OCR error")))
                        else:
                            ocr_text = "\n".join(
                                x.get("ParsedText", "") for x in (payload.get("ParsedResults") or [])
                            ).strip()
                            if not ocr_text:
                                st.error("No readable text found in the Eureka image.")
                            else:
                                lines = [x.strip() for x in ocr_text.splitlines() if x.strip()]
                                parsed = {}
                                unmatched_codes = []

                                def eureka_norm_code(value):
                                    value = str(value or "").upper().strip()
                                    value = value.translate(str.maketrans({"О":"O", "І":"I", "С":"C", "А":"A"}))
                                    return re.sub(r"[^A-Z0-9]", "", value)

                                def eureka_numbers(text):
                                    # Handles 12,345.67, 12345.67 and OCR's 12.345.67 formats.
                                    found = re.findall(r"(?<![A-Z])\d[\d,]*(?:\.\d+)*", text, flags=re.I)
                                    values = []
                                    for token in found:
                                        cleaned = token.replace(",", "")
                                        if cleaned.count(".") > 1:
                                            pieces = cleaned.split(".")
                                            cleaned = "".join(pieces[:-1]) + "." + pieces[-1]
                                        try:
                                            values.append(float(cleaned))
                                        except ValueError:
                                            pass
                                    return values

                                for outlet in eureka_outlets:
                                    code = eureka_norm_code(outlet.get("short_name"))
                                    if not code:
                                        continue
                                    for idx, line in enumerate(lines):
                                        # Match the short code as a distinct token, not inside another word.
                                        normalized_line = eureka_norm_code(line)
                                        if not re.search(r"(?<![A-Z0-9])" + re.escape(code) + r"(?![A-Z0-9])", line.upper()):
                                            # OCR may merge spacing/punctuation; only accept exact leading code.
                                            if not normalized_line.startswith(code):
                                                continue
                                        tail = line
                                        match = re.search(re.escape(code), eureka_norm_code(line))
                                        if match:
                                            # Prefer numbers after the code on this line.
                                            raw_tail = re.sub(r"^\s*" + re.escape(code), "", line, count=1, flags=re.I)
                                        else:
                                            raw_tail = line
                                        nums = eureka_numbers(raw_tail)
                                        if len(nums) < 2:
                                            # Some OCR layouts put Sale and PAX on following lines.
                                            for next_line in lines[idx + 1:idx + 4]:
                                                more = eureka_numbers(next_line)
                                                if more:
                                                    nums.extend(more)
                                                if len(nums) >= 2:
                                                    break
                                        if len(nums) >= 2:
                                            parsed[outlet["id"]] = {
                                                "Sale": round(float(nums[0]), 2),
                                                "Pax": max(0, int(round(float(nums[1]))))
                                            }
                                        else:
                                            unmatched_codes.append(code)
                                        break

                                st.session_state["eureka_ocr_parsed"] = parsed
                                st.session_state["eureka_ocr_text"] = ocr_text
                                st.session_state["eureka_ocr_date"] = str(eureka_date)
                                if parsed:
                                    st.success(f"Eureka OCR detected {len(parsed)} restaurant rows. Verify the editable table before saving.")
                                else:
                                    st.warning("No complete Eureka Sale + PAX rows were matched. Check the short names and report image.")
                                if unmatched_codes:
                                    st.warning("These short names were found but Sale/PAX values need manual checking: " + ", ".join(sorted(set(unmatched_codes))))
                    except requests.RequestException as exc:
                        st.error("Could not connect to OCR service.")
                        st.caption(str(exc))
                    except Exception as exc:
                        st.error("Eureka image reading failed.")
                        st.caption(str(exc))

            if st.session_state.get("eureka_ocr_text"):
                with st.expander("View text extracted by Eureka OCR"):
                    st.text(st.session_state["eureka_ocr_text"])

            existing_sales = supabase.table("eureka_flash_sales").select("*").eq("sale_date",str(eureka_date)).execute().data or []
            existing_by_id = {x["restaurant_id"]:x for x in existing_sales}
            ocr_values = st.session_state.get("eureka_ocr_parsed", {}) if st.session_state.get("eureka_ocr_date") == str(eureka_date) else {}
            entry_rows=[]
            for label, outlet in zip(outlet_labels,eureka_outlets):
                prior=existing_by_id.get(outlet["id"],{})
                ocr_prior=ocr_values.get(outlet["id"],{})
                entry_rows.append({"Short Name":outlet.get("short_name") or "", "Outlet":label,"Sale":float(ocr_prior.get("Sale", prior.get("sales_amount") or 0)),"Pax":int(ocr_prior.get("Pax", prior.get("pax") or 0))})
            edit_df=st.data_editor(pd.DataFrame(entry_rows), use_container_width=True, hide_index=True, disabled=["Short Name", "Outlet"], key="eureka_outlet_editor")
            if st.button("💾 Save All Eureka Report", key="save_eureka_outlets"):
                records=[]
                invalid_values = False
                for _, row in edit_df.iterrows():
                    outlet=outlet_by_label[row["Outlet"]]
                    sale_value = pd.to_numeric(pd.Series([row["Sale"]]), errors="coerce").iloc[0]
                    pax_value = pd.to_numeric(pd.Series([row["Pax"]]), errors="coerce").iloc[0]
                    if pd.isna(sale_value) or pd.isna(pax_value) or float(sale_value) < 0 or float(pax_value) < 0:
                        invalid_values = True
                        break
                    records.append({"sale_date":str(eureka_date),"restaurant_id":outlet["id"],"sales_amount":round(float(sale_value),2),"pax":int(pax_value),"created_by":st.session_state["user_id"],"updated_at":pd.Timestamp.now(tz="UTC").isoformat()})
                if invalid_values:
                    st.error("Sale and PAX must be valid non-negative numbers. Nothing was saved.")
                    st.stop()
                supabase.table("eureka_flash_sales").upsert(records,on_conflict="sale_date,restaurant_id").execute()
                supabase.table("eureka_daily_summary").upsert({"sale_date":str(eureka_date),"visitor_count":visitor_count,"plaza_sales":plaza_sales,"mobile_canteen_sales":mobile_sales,"video_feedback":video_feedback,"repup_feedback":repup_feedback,"prepared_by":prepared_by,"updated_at":pd.Timestamp.now(tz="UTC").isoformat()},on_conflict="sale_date").execute()
                st.session_state.pop("eureka_ocr_parsed", None)
                st.session_state.pop("eureka_ocr_text", None)
                st.session_state.pop("eureka_ocr_date", None)
                st.success("Complete Eureka daily report saved successfully.")
                st.rerun()

            st.divider()
            st.subheader("📊 Eureka Daily Flash Sale & Lunch % Report")
            report_date = st.date_input("Report View Date", value=today_india, key="eureka_view_date")
            month_start = report_date.replace(day=1)
            daily_rows = supabase.table("eureka_flash_sales").select("*").eq("sale_date",str(report_date)).execute().data or []
            mtd_rows = supabase.table("eureka_flash_sales").select("*").gte("sale_date",str(month_start)).lte("sale_date",str(report_date)).execute().data or []
            daily_summary_rows = supabase.table("eureka_daily_summary").select("*").eq("sale_date",str(report_date)).limit(1).execute().data or []
            mtd_summary_rows = supabase.table("eureka_daily_summary").select("visitor_count").gte("sale_date",str(month_start)).lte("sale_date",str(report_date)).execute().data or []
            ds=daily_summary_rows[0] if daily_summary_rows else {}
            daily_visitors=int(ds.get("visitor_count") or 0)
            mtd_visitors=sum(int(x.get("visitor_count") or 0) for x in mtd_summary_rows)
            daily_map={x["restaurant_id"]:x for x in daily_rows}
            mtd_map={}
            for x in mtd_rows:
                m=mtd_map.setdefault(x["restaurant_id"],{"sales":0.0,"pax":0})
                m["sales"]+=float(x.get("sales_amount") or 0); m["pax"]+=int(x.get("pax") or 0)
            table_rows=[]; lunch_total=0.0; lunch_pax=0; mtd_total=0.0
            for outlet in eureka_outlets:
                d=daily_map.get(outlet["id"],{}); m=mtd_map.get(outlet["id"],{"sales":0.0,"pax":0})
                sale=float(d.get("sales_amount") or 0); pax=int(d.get("pax") or 0); mtd_sale=float(m["sales"])
                lunch_total+=sale; lunch_pax+=pax; mtd_total+=mtd_sale
                table_rows.append({"Outlets":outlet["name"],"Sale":sale,"Pax":pax,"APC":round(sale/pax) if pax else 0,"APV":round(sale/daily_visitors) if daily_visitors else 0,"MTD SALE":mtd_sale,"MTD APC":round(mtd_sale/m["pax"]) if m["pax"] else 0,"MTD APV":round(mtd_sale/mtd_visitors) if mtd_visitors else 0})
            snacks=float(ds.get("plaza_sales") or 0)+float(ds.get("mobile_canteen_sales") or 0)
            grand=lunch_total+snacks
            lunch_pct=(lunch_total/grand*100) if grand else 0
            st.caption(f"Date: {report_date.strftime('%d/%m/%Y')} | Daily Visitors: {daily_visitors:,} | MTD Visitors: {mtd_visitors:,}")
            st.dataframe(pd.DataFrame(table_rows),use_container_width=True,hide_index=True)
            lunch_apc = lunch_total / lunch_pax if lunch_pax else 0
            lunch_apv = lunch_total / daily_visitors if daily_visitors else 0
            st.write(f"**LUNCH TOTAL:** ₹{lunch_total:,.2f} | PAX: {lunch_pax:,} | APC: ₹{lunch_apc:,.0f} | APV: ₹{lunch_apv:,.0f}")
            st.caption(f"MTD Visitors: {mtd_visitors:,} | MTD Lunch Sales: ₹{mtd_total:,.2f} | MTD APC: ₹{mtd_total / sum(int(x.get('pax') or 0) for x in mtd_rows):,.0f}" if sum(int(x.get('pax') or 0) for x in mtd_rows) else f"MTD Visitors: {mtd_visitors:,} | MTD Lunch Sales: ₹{mtd_total:,.2f} | MTD APC: —")
            st.write(f"**LUNCH %:** {lunch_pct:.0f}%")
            st.write(f"**PLAZA:** ₹{float(ds.get('plaza_sales') or 0):,.2f}")
            st.write(f"**MOBILE CANTEEN:** ₹{float(ds.get('mobile_canteen_sales') or 0):,.2f}")
            st.write(f"**SNACKS TOTAL:** ₹{snacks:,.2f}")
            st.write(f"**GRAND TOTAL:** ₹{grand:,.2f}")
            st.write(f"**MTD PARK TOTAL SALE:** ₹{mtd_total + sum(float(x.get('plaza_sales') or 0)+float(x.get('mobile_canteen_sales') or 0) for x in (supabase.table('eureka_daily_summary').select('plaza_sales,mobile_canteen_sales').gte('sale_date',str(month_start)).lte('sale_date',str(report_date)).execute().data or [])):,.2f}")
            st.write(f"VIDEO FEEDBACK: {int(ds.get('video_feedback') or 0)} | REPUP FEEDBACK: {int(ds.get('repup_feedback') or 0)} | Prepared By: {ds.get('prepared_by') or 'Team Eureka'}")
    except Exception as e:
        st.error("Eureka module needs its separate Supabase tables. Run the supplied SQL setup file first.")
        st.caption(str(e))
