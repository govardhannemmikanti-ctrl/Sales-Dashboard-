import streamlit as st
from supabase import create_client
import requests
import re
from PIL import Image
from io import BytesIO
from datetime import date, timedelta


def normalize_code(value):
    """Normalize OCR text/code while correcting common Cyrillic lookalikes."""
    value = str(value or "").strip().upper().translate(str.maketrans({
        "С": "C", "А": "A", "З": "3", "О": "O", "І": "I", "В": "B"
    }))
    return re.sub(r"[^A-Z0-9]", "", value)


def parse_ocr_amount(value):
    """Convert OCR amounts such as 20,561.90 or 20.561.90 to 20561.90."""
    raw = re.sub(r"[^0-9,.]", "", str(value or "")).replace(",", "")
    if not raw:
        return None
    if raw.count(".") > 1:
        parts = raw.split(".")
        raw = "".join(parts[:-1]) + "." + parts[-1]
    try:
        number = round(float(raw), 2)
        return number if number > 0 else None
    except (TypeError, ValueError):
        return None


def parse_code_amount_rows(ocr_text, code_to_outlet):
    """Parse only code/amount pairs that appear on the same or adjacent lines.

    Deliberately does not zip separate code and amount lists: that can assign
    one outlet's sales to another when OCR misses a row.
    """
    lines = [line.strip() for line in str(ocr_text or "").splitlines() if line.strip()]
    normalized_codes = {normalize_code(k): v for k, v in code_to_outlet.items()}
    rows, seen, warnings = [], set(), []
    code_pattern = re.compile(r"(?<![A-Z0-9])([A-Z0-9]{2,8})(?![A-Z0-9])", re.I)
    amount_pattern = re.compile(r"(?<![A-Z])(?:₹\s*)?([0-9][0-9,.]*[0-9]|[0-9])")

    def code_matches_in_line(line):
        found = []
        for match in code_pattern.finditer(line.upper()):
            candidate = normalize_code(match.group(1))
            if candidate in normalized_codes:
                found.append((candidate, match.start(), match.end()))
        return found

    def amounts_in_segment(segment):
        values = []
        for match in amount_pattern.finditer(segment):
            value = parse_ocr_amount(match.group(1))
            if value is not None:
                values.append(value)
        return values

    for i, line in enumerate(lines):
        code_matches = code_matches_in_line(line)
        if not code_matches:
            continue
        for position, (code, _, code_end) in enumerate(code_matches):
            if code in seen:
                warnings.append(f"Duplicate code {code} was detected; check the report manually.")
                continue
            next_code_start = code_matches[position + 1][1] if position + 1 < len(code_matches) else len(line)
            # The amount belongs to the text after this code and before the next code.
            values = amounts_in_segment(line[code_end:next_code_start])
            # A code-only line may have its amount on the immediately following line.
            if not values and position == len(code_matches) - 1 and i + 1 < len(lines) and not code_matches_in_line(lines[i + 1]):
                values = amounts_in_segment(lines[i + 1])
            if values:
                outlet = normalized_codes[code]
                rows.append({"Code": code, "Outlet": outlet["name"], "Sales Amount (₹)": values[0]})
                seen.add(code)
            else:
                warnings.append(f"No amount could be safely paired with code {code}.")
    return rows, warnings

st.set_page_config(
    page_title="Flash Sales Dashboard",
    page_icon="📊",
    layout="wide"
)

if st.session_state.get("main_login_type") != "Mobile Canteen":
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
        login_type = st.selectbox(
            "Login Type",
            ["Admin / Manager", "Eureka Restaurant Incharge", "Mobile Canteen"],
            key="main_login_type"
        )
        if login_type == "Admin / Manager":
            login_identity = st.text_input("Email")
        elif login_type == "Eureka Restaurant Incharge":
            login_identity = st.text_input("Incharge Mobile Number")
        else:
            login_identity = st.text_input("Mobile Canteen Email")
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
        .limit(1)
        .execute()
    )
    incharge_record = (incharge_check.data or [None])[0]
except Exception:
    incharge_record = None

# An incharge account must never fall through to the legacy profile dashboard.
if incharge_record and not incharge_record.get("active"):
    st.error("Your Eureka incharge access is disabled. Contact Admin.")
    if st.button("Logout", key="disabled_eureka_logout"):
        supabase.auth.sign_out()
        st.session_state.clear()
        st.rerun()
    st.stop()

active_incharge = incharge_record if incharge_record and incharge_record.get("active") else None

if active_incharge:
    import pandas as pd
    from datetime import date
    today_eureka = pd.Timestamp.now(tz="Asia/Kolkata").date()
    st.title("🍽️ Eureka Flash Sales — Restaurant Incharge")
    st.info(f"Logged in: {active_incharge['restaurant_name']} | {active_incharge['mobile_number']}")
    selected_day = st.date_input(
        "Entry Date (Today Only)",
        value=today_eureka,
        min_value=today_eureka,
        max_value=today_eureka,
        key="eureka_incharge_entry_date"
    )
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
        mtd_as_of = st.date_input(
            "MTD Till Date",
            value=today_eureka,
            min_value=today_eureka.replace(day=1),
            max_value=today_eureka,
            key="eureka_incharge_mtd_date"
        )
        month_start = mtd_as_of.replace(day=1)
        own_rows = (
            supabase.table("eureka_flash_sales")
            .select("sale_date,sales_amount,pax")
            .eq("restaurant_id", active_incharge["restaurant_id"])
            .gte("sale_date", str(month_start))
            .lte("sale_date", str(mtd_as_of))
            .order("sale_date", desc=True)
            .execute().data or []
        )
        history_rows = (
            supabase.table("eureka_flash_sales")
            .select("sale_date,sales_amount,pax")
            .eq("restaurant_id", active_incharge["restaurant_id"])
            .order("sale_date", desc=True)
            .limit(500)
            .execute().data or []
        )
        
        own_df = pd.DataFrame(
            history_rows,
            columns=["sale_date", "sales_amount", "pax"]
        )

        mtd_df = pd.DataFrame(
            own_rows,
            columns=["sale_date", "sales_amount", "pax"]
        )

        if not own_df.empty:
            own_df["sale_date"] = pd.to_datetime(
                own_df["sale_date"]
            ).dt.date

        if not mtd_df.empty:
            mtd_df["sale_date"] = pd.to_datetime(
                mtd_df["sale_date"]
            ).dt.date

        mtd_sale = float(mtd_df["sales_amount"].sum())
        mtd_pax = int(mtd_df["pax"].sum())

        st.metric("MTD Sales", f"₹{mtd_sale:,.2f}")
        st.metric("MTD PAX", f"{mtd_pax:,}")
        st.metric(
            "MTD APC",
            f"₹{mtd_sale/mtd_pax:,.2f}" if mtd_pax else "—"
        )

        st.dataframe(
            own_df,
            use_container_width=True,
            hide_index=True
        )

        own_buffer = BytesIO()
        with pd.ExcelWriter(
            own_buffer,
            engine="openpyxl"
        ) as writer:
            own_df.to_excel(
                writer,
                sheet_name="My Daily Sales",
                index=False
            )

        st.download_button(
            "📥 Download My Sales Report",
            data=own_buffer.getvalue(),
            file_name=f"Eureka_Incharge_Sales_{today_eureka}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="eureka_incharge_download"
        )

    except Exception as e:
        st.error("Eureka incharge entry is not ready. Ask Admin to run the Eureka SQL setup.")
        st.caption(str(e))
    if st.button("Logout"):
        supabase.auth.sign_out()
        st.session_state.clear()
        st.rerun()
    st.stop()


# Mobile Canteen accounts use their own Auth user and mc_profiles row.
# This branch runs before the legacy profiles lookup, so the two login systems
# remain independent.
try:
    mc_profile_result = (
        supabase.table("mc_profiles")
        .select("id,mobile_number,full_name,role,active")
        .eq("id", st.session_state.user_id)
        .limit(1)
        .execute()
    )
    mc_profile = (mc_profile_result.data or [None])[0]
except Exception:
    mc_profile = None

if mc_profile:
    if not mc_profile.get("active"):
        st.error("Your Mobile Canteen account is inactive. Contact Admin.")
        if st.button("Logout", key="mc_inactive_logout"):
            supabase.auth.sign_out()
            st.session_state.clear()
            st.rerun()
        st.stop()

    import pandas as pd
    mc_role = mc_profile.get("role")
    st.title("📦 Mobile Canteen Stock Management")

    if st.button("Logout", key="mc_logout"):
        supabase.auth.sign_out()
        st.session_state.clear()
        st.rerun()

    # Master-data controls are visible only to Mobile Canteen Admin.
    if str(mc_role or "").strip().lower() == "admin":
        st.divider()
        st.subheader("🔐 Admin – Outlet / Location Management")

        with st.form("mc_create_outlet_form", clear_on_submit=True):
            new_outlet_name = st.text_input("New Outlet / Location Name").strip()
            create_outlet = st.form_submit_button("Create Outlet")

        if create_outlet:
            if not new_outlet_name:
                st.error("Please enter an outlet name.")
            else:
                try:
                    existing = (supabase.table("mc_outlets").select("id,outlet_name")
                                .ilike("outlet_name", new_outlet_name).limit(1).execute().data or [])
                    if existing:
                        st.warning("An outlet with this name already exists.")
                    else:
                        supabase.table("mc_outlets").insert({"outlet_name": new_outlet_name, "active": True}).execute()
                        st.success(f"Outlet '{new_outlet_name}' created successfully.")
                        st.rerun()
                except Exception as exc:
                    st.error("Could not create outlet. Check mc_outlets INSERT permission/RLS for Mobile Canteen Admin.")
                    st.caption(str(exc))

        try:
            all_mc_outlets = (supabase.table("mc_outlets").select("id,outlet_name,active")
                              .order("outlet_name").execute().data or [])
            if all_mc_outlets:
                st.caption("Manage outlet status")
                outlet_admin_options = {f"{o['outlet_name']} ({'Active' if o.get('active') else 'Inactive'})": o for o in all_mc_outlets}
                selected_outlet_admin = st.selectbox("Select Outlet", list(outlet_admin_options), key="mc_admin_outlet_select")
                chosen_outlet = outlet_admin_options[selected_outlet_admin]
                edited_outlet_name = st.text_input("Outlet Name", value=chosen_outlet.get("outlet_name", ""), key=f"mc_outlet_name_{chosen_outlet['id']}")
                c1, c2 = st.columns(2)
                with c1:
                    if st.button("Save Outlet Name", key=f"mc_save_outlet_{chosen_outlet['id']}"):
                        if not edited_outlet_name.strip():
                            st.error("Outlet name cannot be empty.")
                        else:
                            try:
                                supabase.table("mc_outlets").update({"outlet_name": edited_outlet_name.strip()}).eq("id", chosen_outlet["id"]).execute()
                                st.success("Outlet name updated.")
                                st.rerun()
                            except Exception as exc:
                                st.error("Could not update outlet. Check mc_outlets UPDATE permission/RLS.")
                                st.caption(str(exc))
                with c2:
                    action = "Deactivate Outlet" if chosen_outlet.get("active") else "Activate Outlet"
                    if st.button(action, key=f"mc_toggle_outlet_{chosen_outlet['id']}"):
                        try:
                            supabase.table("mc_outlets").update({"active": not bool(chosen_outlet.get("active"))}).eq("id", chosen_outlet["id"]).execute()
                            st.success(f"Outlet {action.split()[0].lower()}d successfully.")
                            st.rerun()
                        except Exception as exc:
                            st.error("Could not change outlet status. Check mc_outlets UPDATE permission/RLS.")
                            st.caption(str(exc))
                st.dataframe(pd.DataFrame(all_mc_outlets), use_container_width=True, hide_index=True)
        except Exception as exc:
            st.warning("Unable to load outlet management. Check mc_outlets SELECT permission.")
            st.caption(str(exc))

        st.divider()
        st.subheader("🔐 Admin – Item Management")
        category_options = ["Food", "Beverages", "Desert", "Smokes", "Others", "Ganarel", "Grocery"]
        unit_options = ["Nos", "Tins", "Bottles", "Liters", "kg"]
        with st.form("mc_create_item_form", clear_on_submit=True):
            new_item_name = st.text_input("New Item Name").strip()
            new_item_category = st.selectbox("Category", category_options, index=category_options.index("Grocery"))
            new_item_unit = st.selectbox("Unit", unit_options)
            create_item = st.form_submit_button("Create Item")
        if create_item:
            if not new_item_name or not new_item_unit:
                st.error("Please enter both item name and unit.")
            else:
                try:
                    existing_item = (supabase.table("mc_items").select("id,item_name")
                                     .ilike("item_name", new_item_name).limit(1).execute().data or [])
                    if existing_item:
                        st.warning("An item with this name already exists.")
                    else:
                        supabase.table("mc_items").insert({
                            "item_name": new_item_name,
                            "category": new_item_category or "General",
                            "unit": new_item_unit,
                            "active": True
                        }).execute()
                        st.success(f"Item '{new_item_name}' created successfully.")
                        st.rerun()
                except Exception as exc:
                    st.error("Could not create item. Check mc_items INSERT permission/RLS for Mobile Canteen Admin.")
                    st.caption(str(exc))

        try:
            all_mc_items = (supabase.table("mc_items").select("id,item_name,category,unit,active")
                            .order("item_name").execute().data or [])
            if all_mc_items:
                st.caption("Manage item details and status")
                item_admin_options = {f"{i['item_name']} ({'Active' if i.get('active') else 'Inactive'})": i for i in all_mc_items}
                selected_item_admin = st.selectbox("Select Item", list(item_admin_options), key="mc_admin_item_select")
                chosen_item = item_admin_options[selected_item_admin]
                edit_item_name = st.text_input("Item Name", value=chosen_item.get("item_name", ""), key=f"mc_item_name_{chosen_item['id']}")
                current_category = chosen_item.get("category") or "Others"
                current_unit = chosen_item.get("unit") or "Nos"
                edit_category_options = category_options + ([current_category] if current_category not in category_options else [])
                edit_unit_options = unit_options + ([current_unit] if current_unit not in unit_options else [])
                edit_item_category = st.selectbox(
                    "Item Category", edit_category_options,
                    index=edit_category_options.index(current_category),
                    key=f"mc_item_category_{chosen_item['id']}"
                )
                edit_item_unit = st.selectbox(
                    "Item Unit", edit_unit_options,
                    index=edit_unit_options.index(current_unit),
                    key=f"mc_item_unit_{chosen_item['id']}"
                )
                c1, c2 = st.columns(2)
                with c1:
                    if st.button("Save Item Details", key=f"mc_save_item_{chosen_item['id']}"):
                        if not edit_item_name.strip() or not edit_item_unit.strip():
                            st.error("Item name and unit cannot be empty.")
                        else:
                            try:
                                supabase.table("mc_items").update({
                                    "item_name": edit_item_name.strip(),
                                    "category": edit_item_category.strip() or "General",
                                    "unit": edit_item_unit.strip()
                                }).eq("id", chosen_item["id"]).execute()
                                st.success("Item details updated.")
                                st.rerun()
                            except Exception as exc:
                                st.error("Could not update item. Check mc_items UPDATE permission/RLS.")
                                st.caption(str(exc))
                with c2:
                    action = "Deactivate Item" if chosen_item.get("active") else "Activate Item"
                    if st.button(action, key=f"mc_toggle_item_{chosen_item['id']}"):
                        try:
                            supabase.table("mc_items").update({"active": not bool(chosen_item.get("active"))}).eq("id", chosen_item["id"]).execute()
                            st.success("Item status updated.")
                            st.rerun()
                        except Exception as exc:
                            st.error("Could not change item status. Check mc_items UPDATE permission/RLS.")
                            st.caption(str(exc))
                st.dataframe(pd.DataFrame(all_mc_items), use_container_width=True, hide_index=True)
        except Exception as exc:
            st.warning("Unable to load item management. Check mc_items SELECT permission.")
            st.caption(str(exc))

    try:
        # Keep all outlets for historical display/filtering, but allow transactions only
        # against currently active outlets.
        all_outlets = supabase.table("mc_outlets").select("id,outlet_name,active").order("outlet_name").execute().data or []
        outlets = [x for x in all_outlets if x.get("active")]
        all_items = supabase.table("mc_items").select("id,item_name,category,unit,active").order("item_name").execute().data or []
        items = [x for x in all_items if x.get("active")]
        balances = supabase.table("mc_stock_balances").select("outlet_id,item_id,quantity,updated_at").execute().data or []
        outlet_names = {x["id"]: x["outlet_name"] for x in all_outlets}
        item_map = {x["id"]: x for x in all_items}
        outlet_filter_labels = {"All Outlets": None}
        outlet_filter_labels.update({x["outlet_name"]: x["id"] for x in all_outlets})
        item_filter_labels = {"All Items": None}
        item_filter_labels.update({f"{x['item_name']} ({x.get('unit') or 'unit'})": x["id"] for x in all_items})

        st.subheader("Current Stock Balance")
        balance_filter_col1, balance_filter_col2 = st.columns(2)
        with balance_filter_col1:
            balance_filter_label = st.selectbox(
                "Filter Current Stock by Outlet",
                list(outlet_filter_labels.keys()),
                key="mc_balance_outlet_filter"
            )
        with balance_filter_col2:
            balance_item_label = st.selectbox(
                "Filter Current Stock by Item",
                list(item_filter_labels.keys()),
                key="mc_balance_item_filter"
            )
        selected_balance_outlet = outlet_filter_labels[balance_filter_label]
        selected_balance_item = item_filter_labels[balance_item_label]
        balance_rows = []
        for row in balances:
            if selected_balance_outlet is not None and row.get("outlet_id") != selected_balance_outlet:
                continue
            if selected_balance_item is not None and row.get("item_id") != selected_balance_item:
                continue
            item = item_map.get(row.get("item_id"), {})
            balance_rows.append({
                "Outlet": outlet_names.get(row.get("outlet_id"), f"Outlet {row.get('outlet_id')}"),
                "Item": item.get("item_name", f"Item {row.get('item_id')}"),
                "Quantity": float(row.get("quantity") or 0),
                "Unit": item.get("unit", "")
            })
        if balance_rows:
            st.dataframe(pd.DataFrame(balance_rows), use_container_width=True, hide_index=True)
        else:
            st.info("No stock balances found for the selected outlet and item.")

        st.divider()
        st.subheader("Stock Transaction Entry")
        if not outlets or not items:
            st.warning("Admin must create at least one active outlet and one active item before transactions can be entered.")
        else:
            outlet_labels = {x["outlet_name"]: x["id"] for x in outlets}
            item_labels = {f"{x['item_name']} ({x.get('unit') or 'unit'})": x["id"] for x in items}
            with st.form("mc_stock_transaction_form"):
                transaction_type = st.selectbox("Transaction Type", ["Purchase", "Sale", "Transfer"])
                selected_item_label = st.selectbox("Item", list(item_labels.keys()))
                quantity = st.number_input("Quantity", min_value=0.001, value=1.0, step=1.0, format="%.3f")
                from_outlet_label = None
                to_outlet_label = None
                unit_cost = 0.0
                if transaction_type == "Purchase":
                    to_outlet_label = st.selectbox("Purchase To Outlet", list(outlet_labels.keys()))
                    unit_cost = st.number_input("Unit Cost", min_value=0.0, value=0.0, step=1.0)
                elif transaction_type == "Sale":
                    from_outlet_label = st.selectbox("Sale From Outlet", list(outlet_labels.keys()))
                else:
                    from_outlet_label = st.selectbox("Transfer From Outlet", list(outlet_labels.keys()), key="mc_transfer_from")
                    to_options = [name for name in outlet_labels if name != from_outlet_label]
                    to_outlet_label = st.selectbox("Transfer To Outlet", to_options) if to_options else None
                notes = st.text_input("Remarks (optional)")
                save_transaction = st.form_submit_button("Save Stock Transaction")

            if save_transaction:
                if transaction_type == "Transfer" and not to_outlet_label:
                    st.error("Create another active outlet before making a transfer.")
                else:
                    rpc_args = {
                        "p_transaction_type": transaction_type.lower(),
                        "p_item_id": item_labels[selected_item_label],
                        "p_quantity": float(quantity),
                        "p_from_outlet_id": outlet_labels[from_outlet_label] if from_outlet_label else None,
                        "p_to_outlet_id": outlet_labels[to_outlet_label] if to_outlet_label else None,
                        "p_unit_cost": float(unit_cost),
                        "p_notes": notes.strip() or None
                    }
                    try:
                        supabase.rpc("mc_record_stock_transaction", rpc_args).execute()
                        st.success("Stock transaction saved successfully. Stock balance updated.")
                        st.rerun()
                    except Exception as exc:
                        st.error("Stock transaction failed. Please check available stock and the selected details.")
                        st.caption(str(exc))

        st.divider()
        st.subheader("Stock Transaction History")
        filter_col1, filter_col2, filter_col3, filter_col4 = st.columns(4)
        today = date.today()
        with filter_col1:
            history_outlet_label = st.selectbox(
                "Filter History by Outlet",
                list(outlet_filter_labels.keys()),
                key="mc_history_outlet_filter"
            )
        with filter_col2:
            history_item_label = st.selectbox(
                "Filter History by Item",
                list(item_filter_labels.keys()),
                key="mc_history_item_filter"
            )
        with filter_col3:
            history_from_date = st.date_input(
                "From Date", value=today - timedelta(days=30), key="mc_history_from_date"
            )
        with filter_col4:
            history_to_date = st.date_input(
                "To Date", value=today, key="mc_history_to_date"
            )

        if history_from_date > history_to_date:
            st.warning("From Date cannot be later than To Date.")
            ledger_rows = []
        else:
            from_iso = f"{history_from_date.isoformat()}T00:00:00+05:30"
            to_exclusive_iso = f"{(history_to_date + timedelta(days=1)).isoformat()}T00:00:00+05:30"
            ledger_rows = (
                supabase.table("mc_stock_ledger")
                .select("id,transaction_type,item_id,from_outlet_id,to_outlet_id,quantity,unit_cost,notes,created_at")
                .gte("created_at", from_iso)
                .lt("created_at", to_exclusive_iso)
                .order("created_at", desc=True)
                .limit(1000)
                .execute().data or []
            )
        selected_history_outlet = outlet_filter_labels[history_outlet_label]
        selected_history_item = item_filter_labels[history_item_label]
        history = []
        for row in ledger_rows:
            created_at = pd.to_datetime(row.get("created_at"), errors="coerce", utc=True)
            if pd.isna(created_at):
                continue
            created_at = created_at.tz_convert("Asia/Kolkata")
            transaction_date = created_at.date()
            if not (history_from_date <= transaction_date <= history_to_date):
                continue
            if selected_history_outlet is not None and selected_history_outlet not in (
                row.get("from_outlet_id"), row.get("to_outlet_id")
            ):
                continue
            if selected_history_item is not None and row.get("item_id") != selected_history_item:
                continue
            item = item_map.get(row.get("item_id"), {})
            history.append({
                "Date": created_at.strftime("%Y-%m-%d %H:%M:%S"),
                "Type": row.get("transaction_type"),
                "Item": item.get("item_name", f"Item {row.get('item_id')}"),
                "From Outlet": outlet_names.get(row.get("from_outlet_id"), "—"),
                "To Outlet": outlet_names.get(row.get("to_outlet_id"), "—"),
                "Quantity": float(row.get("quantity") or 0),
                "Unit Cost": float(row.get("unit_cost") or 0),
                "Remarks": row.get("notes") or ""
            })
        if history:
            st.dataframe(pd.DataFrame(history), use_container_width=True, hide_index=True)
        else:
            st.info("No stock transactions found for the selected outlet, item and date range.")

    except Exception as exc:
        st.error("Mobile Canteen tables are not ready or access is not configured. Please verify mc_profiles, mc_outlets, mc_items, mc_stock_balances and mc_stock_ledger.")
        st.caption(str(exc))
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


# ADMIN-ONLY MASTER REPORT MENU
# These are navigation choices matching the report menu supplied by the user.
if str(role or "").strip().lower() == "admin":
    st.sidebar.subheader("📚 Master")
    st.sidebar.selectbox(
        "Select Report",
        [
            "Select a report",
            "Sales Daybook by Date",
            "Summary by Date",
            "Summary By Shift",
            "Weekly Manager Report",
            "Sales By Server",
            "Sales By Table",
            "Shop Sales Report",
            "Modifier Sales",
            "Sales By Open Item",
            "User Defined Sales Report",
        ],
        key="admin_master_report_menu",
    )

    
# OUTLET-WISE APV SETTINGS

st.header("Outlet-wise APV Settings")

try:
    result = (
        supabase.table("restaurants")
        .select("id,name,daily_apv_enabled,monthly_apv_enabled")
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
                    value=bool(outlet.get("daily_apv_enabled", True))
                )
                monthly_on = st.checkbox(
                    "MTD APV ON",
                    value=bool(outlet.get("monthly_apv_enabled", True))
                )
                save = st.form_submit_button("Save " + outlet["name"])

            if save:
                supabase.table("restaurants").update({
                    "daily_apv_enabled": daily_on,
                    "monthly_apv_enabled": monthly_on
                }).eq("id", outlet["id"]).execute()
                st.success(outlet["name"] + " settings saved!")
                st.rerun()
    else:
        for outlet in restaurants:
            st.write(
                outlet["name"],
                "| Daily APV:",
                "ON" if outlet.get("daily_apv_enabled") else "OFF",
                "| MTD APV:",
                "ON" if outlet.get("monthly_apv_enabled") else "OFF"
            )
except Exception as e:
    st.error("Unable to load outlet APV settings. Check the restaurant APV columns in Supabase.")
    st.caption(str(e))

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

manager_restaurant_id = user_profile.get("restaurant_id") if role == "manager" else None
if role == "manager":
    outlet_rows = [
        row for row in outlet_rows
        if str(row["id"]) == str(manager_restaurant_id)
    ]
    if not outlet_rows:
        st.error("Your assigned outlet was not found. Contact Admin.")
        st.stop()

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

                            # Match each outlet code only to an amount on the same
                            # line or the immediately following line. Never zip
                            # separate code and amount lists (row shifts are risky).
                            rows_for_review, parse_warnings = parse_code_amount_rows(
                                extracted_text, outlet_code_to_row
                            )
                            if not rows_for_review:
                                st.error(
                                    "No safe code-and-amount pairs were found. "
                                    "Please check the OCR text and enter the amounts manually."
                                )
                                st.session_state.pop("sales_ocr_rows", None)
                            else:
                                st.session_state["sales_ocr_rows"] = rows_for_review
                                st.session_state["sales_ocr_date"] = today_india
                                if parse_warnings:
                                    for warning in parse_warnings:
                                        st.warning(warning)
                                st.success(
                                    f"Detected {len(rows_for_review)} safely matched outlet rows. "
                                    "Review every amount before saving."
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
# Managers request only their assigned outlet's rows from Supabase.
# Admins/viewers retain the full report query according to their database permissions.
sales_query = supabase.table("sales").select("*")
if role == "manager":
    sales_query = sales_query.eq("restaurant_id", manager_restaurant_id)
sales_result = sales_query.execute()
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
                    "BSF": "BSF",  # Confirm the correct outlet name before changing this mapping.
                    "BUT": "BUTTERFLY GARDEN",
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
                    "GLO": "GLOW GARDEN",
                    "JAP": "JAPANESE CAFE",
                    "NPA": "BAKES&BITES",
                    "PRI": "PRINCE STREET COOL JUNCTION",
                    "SHO": "SHOOTINGS",
                    "SHS": "SAHAS TOP",
                    "SOD": "ECOZONE CAFE",
                    "SUN": "SUNFOUNTAIN"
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

                # The supplied historical workbook layout uses:
                # Column C = Date, Column D = Outlet/Code, Column E = Amount.
                if excel_df.shape[1] < 5:
                    st.error("Daily Sales sheet must contain at least columns A to E. Expected Date in C, Outlet in D and Amount in E.")
                    st.stop()

                for _, row in excel_df.iterrows():

                    date_value = row.iloc[2]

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

                    outlet_value = row.iloc[3]
                    amount_value = row.iloc[4]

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
            new_eureka_restaurant = st.text_input("New Eureka Restaurant Name")
            new_eureka_code = st.text_input(
                "Eureka Outlet Short Code (for OCR)", max_chars=10,
                help="Optional unique code printed on the Eureka report."
            )
            add_eureka_restaurant = st.form_submit_button("Add Eureka Restaurant")
        if add_eureka_restaurant:
            clean_name = new_eureka_restaurant.strip()
            clean_code = normalize_code(new_eureka_code)
            if not clean_name:
                st.error("Enter a restaurant name.")
            else:
                try:
                    payload = {"name": clean_name, "active": True}
                    if clean_code:
                        payload["short_code"] = clean_code
                    supabase.table("eureka_restaurants").insert(payload).execute()
                    st.success(f"{clean_name} added to Eureka Restaurant Master.")
                    st.rerun()
                except Exception as add_error:
                    st.error("Could not add restaurant. If you entered a short code, run the Eureka short-code SQL migration first.")
                    st.caption(str(add_error))

        try:
            master_rows = supabase.table("eureka_restaurants").select("id,name,active,short_code").order("name").execute().data or []
            eureka_has_short_code = True
        except Exception:
            master_rows = supabase.table("eureka_restaurants").select("id,name,active").order("name").execute().data or []
            eureka_has_short_code = False
            st.warning("Eureka short-code column is not installed yet. Run the SQL migration supplied with this app to enable Eureka OCR codes.")
        if master_rows:
            st.dataframe(pd.DataFrame(master_rows), use_container_width=True, hide_index=True)
            if eureka_has_short_code:
                code_options = {f"{x['name']} (Code: {x.get('short_code') or 'Not set'})": x for x in master_rows}
                chosen_code_label = st.selectbox("Select Eureka restaurant to edit short code", list(code_options.keys()), key="eureka_code_select")
                chosen_code_row = code_options[chosen_code_label]
                with st.form("eureka_update_short_code"):
                    revised_eureka_code = st.text_input("Short Code", value=chosen_code_row.get("short_code") or "", max_chars=10)
                    save_eureka_code = st.form_submit_button("Save Eureka Short Code")
                if save_eureka_code:
                    code_value = normalize_code(revised_eureka_code)
                    if not code_value:
                        st.error("Enter a short code.")
                    elif any(x["id"] != chosen_code_row["id"] and normalize_code(x.get("short_code")) == code_value for x in master_rows):
                        st.error("This Eureka short code is already assigned.")
                    else:
                        supabase.table("eureka_restaurants").update({"short_code": code_value}).eq("id", chosen_code_row["id"]).execute()
                        st.success("Eureka short code saved.")
                        st.rerun()
            master_options = {f"{x['name']} — {'Active' if x['active'] else 'Disabled'}": x for x in master_rows}
            master_label = st.selectbox("Select Eureka restaurant to change status", list(master_options.keys()), key="eureka_restaurant_status")
            selected_master = master_options[master_label]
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
        eureka_restaurants = supabase.table("eureka_restaurants").select("id,name,active").eq("active", True).order("name").execute().data or []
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
        try:
            eureka_outlets = supabase.table("eureka_restaurants").select("id,name,active,short_code").eq("active", True).order("name").execute().data or []
            eureka_codes_available = True
        except Exception:
            eureka_outlets = supabase.table("eureka_restaurants").select("id,name,active").eq("active", True).order("name").execute().data or []
            eureka_codes_available = False
        if not eureka_outlets:
            st.warning("First add Eureka restaurant names in the Eureka Restaurant Master above.")
        else:
            eureka_date = st.date_input("Eureka Report Date", value=today_india, key="eureka_report_date")
            if st.session_state.get("eureka_ocr_date") != str(eureka_date):
                st.session_state.pop("eureka_ocr_parsed", None)
                st.session_state.pop("eureka_ocr_text", None)
                st.session_state["eureka_ocr_date"] = str(eureka_date)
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
            # Admin-only OCR for Eureka outlet sale and PAX columns.
            eureka_image = st.file_uploader("Upload Eureka Daily Report Image (JPG/PNG)", type=["jpg", "jpeg", "png"], key="eureka_ocr_upload")
            if st.button("Read Eureka Sale & PAX from Image", disabled=eureka_image is None, key="eureka_run_ocr"):
                api_key = st.secrets.get("ocr_space_api_key", "")
                if not api_key:
                    st.error("Add ocr_space_api_key to Streamlit Secrets to use OCR.")
                else:
                    try:
                        img = Image.open(BytesIO(eureka_image.getvalue())).convert("RGB")
                        img.thumbnail((1800, 1800))
                        buff = BytesIO(); img.save(buff, format="JPEG", quality=82, optimize=True)
                        response = requests.post("https://api.ocr.space/parse/image", headers={"apikey":api_key}, data={"language":"eng","isOverlayRequired":"false","OCREngine":"2"}, files={"file":("eureka.jpg",buff.getvalue(),"image/jpeg")}, timeout=90)
                        response.raise_for_status(); payload = response.json()
                        if payload.get("IsErroredOnProcessing"):
                            st.error("OCR could not read this image. Please upload a clearer report.")
                        else:
                            ocr_text = "\n".join(x.get("ParsedText","") for x in (payload.get("ParsedResults") or []))
                            parsed = {}
                            eureka_code_map = {}
                            for outlet in eureka_outlets:
                                code = normalize_code(outlet.get("short_code"))
                                if code:
                                    eureka_code_map[code] = outlet
                            if eureka_code_map:
                                safe_rows, safe_warnings = parse_code_amount_rows(ocr_text, eureka_code_map)
                                for safe_row in safe_rows:
                                    outlet = next((x for x in eureka_outlets if x["name"] == safe_row["Outlet"]), None)
                                    if outlet:
                                        # PAX is read from a second numeric value on the same line
                                        # only when available; otherwise leave it for manual review.
                                        code = safe_row["Code"]
                                        pax_value = 0
                                        for ocr_line in ocr_text.splitlines():
                                            code_match = re.search(rf"(?<![A-Z0-9]){re.escape(code)}(?![A-Z0-9])", ocr_line, re.I)
                                            if not code_match:
                                                continue
                                            segment_end = len(ocr_line)
                                            for other_code in eureka_code_map:
                                                if other_code == code:
                                                    continue
                                                other_match = re.search(rf"(?<![A-Z0-9]){re.escape(other_code)}(?![A-Z0-9])", ocr_line[code_match.end():], re.I)
                                                if other_match:
                                                    segment_end = min(segment_end, code_match.end() + other_match.start())
                                            sale_pax_segment = ocr_line[code_match.end():segment_end]
                                            numeric_tokens = re.findall(r"\d[\d,.]*", sale_pax_segment)
                                            if len(numeric_tokens) >= 2:
                                                try:
                                                    pax_value = int(float(numeric_tokens[1].replace(",", "")))
                                                except Exception:
                                                    pax_value = 0
                                            break
                                        parsed[outlet["id"]] = {"Sale": safe_row["Sales Amount (₹)"], "Pax": pax_value}
                                for warning in safe_warnings:
                                    st.warning(warning)
                            else:
                                # Name matching fallback is deliberately conservative.
                                for outlet in eureka_outlets:
                                    normalized_name = normalize_code(outlet.get("name", ""))
                                    for line in ocr_text.splitlines():
                                        if normalized_name and normalized_name in normalize_code(line):
                                            nums = re.findall(r"\d[\d,.]*", line)
                                            if len(nums) >= 2:
                                                sale_value = parse_ocr_amount(nums[-2])
                                                try:
                                                    pax_value = int(float(nums[-1].replace(",", "")))
                                                except Exception:
                                                    pax_value = 0
                                                if sale_value is not None:
                                                    parsed[outlet["id"]] = {"Sale": sale_value, "Pax": pax_value}
                                            break
                            st.session_state["eureka_ocr_parsed"] = parsed
                            st.session_state["eureka_ocr_text"] = ocr_text
                            st.session_state["eureka_ocr_date"] = str(eureka_date)
                            st.success(f"OCR found {len(parsed)} outlet rows. Please verify every value before saving.")
                            if not parsed:
                                st.warning("No outlet rows were matched. Use the manual editable table below.")
                    except Exception as exc:
                        st.error("Eureka OCR failed."); st.caption(str(exc))

            existing_sales = supabase.table("eureka_flash_sales").select("*").eq("sale_date",str(eureka_date)).execute().data or []
            existing_by_id = {x["restaurant_id"]:x for x in existing_sales}
            ocr_values = st.session_state.get("eureka_ocr_parsed", {})
            entry_rows=[]
            for label, outlet in zip(outlet_labels,eureka_outlets):
                prior=existing_by_id.get(outlet["id"],{})
                ocr_prior=ocr_values.get(outlet["id"],{})
                entry_rows.append({"Outlet":label,"Sale":float(ocr_prior.get("Sale", prior.get("sales_amount") or 0)),"Pax":int(ocr_prior.get("Pax", prior.get("pax") or 0))})
            edit_df=st.data_editor(pd.DataFrame(entry_rows), use_container_width=True, hide_index=True, disabled=["Outlet"], key="eureka_outlet_editor")
            if st.button("💾 Save All Eureka Report", key="save_eureka_outlets"):
                records=[]
                try:
                    for _, row in edit_df.iterrows():
                        outlet=outlet_by_label[row["Outlet"]]
                        sale_value = pd.to_numeric(pd.Series([row["Sale"]]), errors="coerce").iloc[0]
                        pax_value = pd.to_numeric(pd.Series([row["Pax"]]), errors="coerce").iloc[0]
                        if pd.isna(sale_value) or pd.isna(pax_value) or float(sale_value) < 0 or int(pax_value) < 0:
                            raise ValueError(f"Invalid Sale or PAX value for {row['Outlet']}.")
                        records.append({"sale_date":str(eureka_date),"restaurant_id":outlet["id"],"sales_amount":round(float(sale_value),2),"pax":int(pax_value),"created_by":st.session_state["user_id"],"updated_at":pd.Timestamp.now(tz="UTC").isoformat()})
                    supabase.table("eureka_flash_sales").upsert(records,on_conflict="sale_date,restaurant_id").execute()
                except Exception as save_error:
                    st.error("Eureka report was not saved. Please check the values and try again.")
                    st.caption(str(save_error))
                    st.stop()
                supabase.table("eureka_daily_summary").upsert({"sale_date":str(eureka_date),"visitor_count":visitor_count,"plaza_sales":plaza_sales,"mobile_canteen_sales":mobile_sales,"video_feedback":video_feedback,"repup_feedback":repup_feedback,"prepared_by":prepared_by,"updated_at":pd.Timestamp.now(tz="UTC").isoformat()},on_conflict="sale_date").execute()
                st.success("Complete Eureka daily report saved successfully.")
                st.rerun()

            st.divider()
            st.subheader("📊 Eureka Daily Flash Sale & Lunch % Report")
            report_date = st.date_input("Daily Report Date", value=today_india, key="eureka_view_date")
            mtd_report_date = st.date_input(
                "MTD Till Date (Select any date)",
                value=report_date,
                key="eureka_mtd_view_date"
            )
            month_start = mtd_report_date.replace(day=1)
            daily_rows = supabase.table("eureka_flash_sales").select("*").eq("sale_date",str(report_date)).execute().data or []
            mtd_rows = supabase.table("eureka_flash_sales").select("*").gte("sale_date",str(month_start)).lte("sale_date",str(mtd_report_date)).execute().data or []
            daily_summary_rows = supabase.table("eureka_daily_summary").select("*").eq("sale_date",str(report_date)).limit(1).execute().data or []
            mtd_summary_rows = supabase.table("eureka_daily_summary").select("visitor_count").gte("sale_date",str(month_start)).lte("sale_date",str(mtd_report_date)).execute().data or []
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
            st.caption(f"Daily Date: {report_date.strftime('%d/%m/%Y')} | MTD Period: {month_start.strftime('%d/%m/%Y')} to {mtd_report_date.strftime('%d/%m/%Y')} | Daily Visitors: {daily_visitors:,} | MTD Visitors: {mtd_visitors:,}")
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
            mtd_summary_full = supabase.table("eureka_daily_summary").select("plaza_sales,mobile_canteen_sales").gte("sale_date",str(month_start)).lte("sale_date",str(mtd_report_date)).execute().data or []
            mtd_park_total = mtd_total + sum(float(x.get("plaza_sales") or 0) + float(x.get("mobile_canteen_sales") or 0) for x in mtd_summary_full)
            st.write(f"**MTD PARK TOTAL SALE:** ₹{mtd_park_total:,.2f}")
            st.write(f"VIDEO FEEDBACK: {int(ds.get('video_feedback') or 0)} | REPUP FEEDBACK: {int(ds.get('repup_feedback') or 0)} | Prepared By: {ds.get('prepared_by') or 'Team Eureka'}")

            # Download the selected day's report and the MTD outlet summary together.
            daily_download_df = pd.DataFrame(table_rows)
            summary_download_df = pd.DataFrame([{
                "Report Date": str(report_date),
                "Daily Visitors": daily_visitors,
                "Lunch Total": lunch_total,
                "Lunch PAX": lunch_pax,
                "Lunch APC": lunch_apc,
                "Lunch APV": lunch_apv,
                "Plaza Sales": float(ds.get("plaza_sales") or 0),
                "Mobile Canteen Sales": float(ds.get("mobile_canteen_sales") or 0),
                "Snacks Total": snacks,
                "Grand Total": grand,
                "Lunch %": lunch_pct,
                "MTD From": str(month_start),
                "MTD Till": str(mtd_report_date),
                "MTD Visitors": mtd_visitors,
                "MTD Lunch Sales": mtd_total,
                "MTD Park Total Sale": mtd_park_total,
                "Video Feedback": int(ds.get("video_feedback") or 0),
                "Repup Feedback": int(ds.get("repup_feedback") or 0),
                "Prepared By": ds.get("prepared_by") or "Team Eureka"
            }])
            report_buffer = BytesIO()
            with pd.ExcelWriter(report_buffer, engine="openpyxl") as writer:
                daily_download_df.to_excel(writer, sheet_name="Daily Outlet Report", index=False)
                summary_download_df.to_excel(writer, sheet_name="Daily and MTD Summary", index=False)
            st.download_button(
                "📥 Download Daily & MTD Excel Report",
                data=report_buffer.getvalue(),
                file_name=f"Eureka_Report_{report_date}_MTD_{mtd_report_date}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="eureka_daily_mtd_download"
            )
    except Exception as e:
        st.error("Eureka module needs its separate Supabase tables. Run the supplied SQL setup file first.")
        st.caption(str(e))
