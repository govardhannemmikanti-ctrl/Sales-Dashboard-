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

