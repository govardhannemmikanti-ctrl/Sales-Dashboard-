
import streamlit as st
import pandas as pd
from io import BytesIO
from datetime import date

st.set_page_config(
    page_title="Flash Sales Dashboard",
    page_icon="📊",
    layout="wide"
)

st.title("📊 Flash Sales Restaurant Dashboard")
st.write("Daily Sales | Monthly Sales | Outlet Performance")

uploaded_file = st.file_uploader(
    "Upload your Flash Sales Excel file",
    type=["xlsx"]
)

if uploaded_file is None:
    st.info("Please upload your Flash Sales .xlsx file.")
    st.stop()

# Read Excel workbook
xls = pd.ExcelFile(uploaded_file)

sheet = next(
    (s for s in xls.sheet_names
     if s.strip().lower() == "daily sales"),
    None
)

if sheet is None:
    st.error("Daily Sales worksheet not found.")
    st.stop()

raw = pd.read_excel(
    uploaded_file,
    sheet_name=sheet,
    header=None
)

# Extract existing sales records
records = []
current_date = None
current_guests = None

for _, row in raw.iterrows():

    d = pd.to_datetime(
        row.iloc[2], errors="coerce"
    )

    outlet = row.iloc[3]
    amount = row.iloc[4]

    if (
        pd.notna(d)
        and str(outlet).strip().lower() == "guest count"
    ):
        current_date = d.normalize()
        current_guests = pd.to_numeric(
            amount, errors="coerce"
        )
        continue

    if current_date is not None and pd.notna(outlet):

        name = str(outlet).strip()
        sales = pd.to_numeric(
            amount, errors="coerce"
        )

        excluded = [
            "guest count",
            "total",
            "total sale",
            "total sales",
            "mtd sale"
        ]

        if (
            name.lower() not in excluded
            and pd.notna(sales)
        ):
            records.append({
                "Date": current_date,
                "Restaurant": name,
                "Sales": float(sales),
                "Guest Count": current_guests
            })

sales_df = pd.DataFrame(
    records,
    columns=[
        "Date",
        "Restaurant",
        "Sales",
        "Guest Count"
    ]
)

# Save data in current app session
if "sales_data" not in st.session_state:
    st.session_state.sales_data = sales_df.copy()

# 1. DAILY SALES ENTRY
st.header("1. Daily Sales Entry")

with st.form("sales_entry"):

    entry_date = st.date_input(
        "Sales Date",
        value=date.today()
    )

    restaurant = st.text_input(
        "Restaurant / Outlet Name"
    )

    sales = st.number_input(
        "Sales Amount (₹)",
        min_value=0.0,
        step=100.0
    )

    guests = st.number_input(
        "Daily Guest Count",
        min_value=0,
        step=1
    )

    submitted = st.form_submit_button(
        "Save Sales"
    )

if submitted:

    if not restaurant.strip():
        st.error("Please enter restaurant name.")

    else:

        data = st.session_state.sales_data.copy()

        selected_date = pd.Timestamp(entry_date)
        name = restaurant.strip()

        match = (
            (data["Date"] == selected_date)
            & (
                data["Restaurant"].str.lower()
                == name.lower()
            )
        )

        if match.any():

            data.loc[match, "Sales"] = sales
            data.loc[match, "Restaurant"] = name

        else:

            new_row = pd.DataFrame([{
                "Date": selected_date,
                "Restaurant": name,
                "Sales": sales,
                "Guest Count": guests
            }])

            data = pd.concat(
                [data, new_row],
                ignore_index=True
            )

        # Preserve the existing daily guest count
        # when adding another outlet with guest count zero
        if guests > 0:
            data.loc[
                data["Date"] == selected_date,
                "Guest Count"
            ] = guests

        st.session_state.sales_data = data

        st.success(
            "Sales saved in this app session!"
        )

# Use session data
data = st.session_state.sales_data.copy()

if data.empty:
    st.warning("No sales records found.")
    st.stop()

data["Date"] = pd.to_datetime(data["Date"])

data["Sales"] = pd.to_numeric(
    data["Sales"], errors="coerce"
).fillna(0)

data["Guest Count"] = pd.to_numeric(
    data["Guest Count"], errors="coerce"
).fillna(0)

# 2. DATE-WISE REPORT
st.header("2. Date-wise Sales Report")

min_date = data["Date"].min().date()
max_date = data["Date"].max().date()

col1, col2 = st.columns(2)

with col1:
    start_date = st.date_input(
        "From Date",
        value=min_date,
        key="from_date"
    )

with col2:
    end_date = st.date_input(
        "To Date",
        value=max_date,
        key="to_date"
    )

if start_date > end_date:
    st.error("From Date cannot be after To Date.")
    st.stop()

filtered = data[
    (data["Date"] >= pd.Timestamp(start_date))
    & (data["Date"] <= pd.Timestamp(end_date))
]

# Every restaurant separately
outlet_report = (
    filtered.groupby(
        "Restaurant",
        as_index=False
    )["Sales"]
    .sum()
    .sort_values(
        "Sales",
        ascending=False
    )
)

st.subheader("Outlet-wise Sales")
st.dataframe(
    outlet_report,
    use_container_width=True
)

# Daily summary
daily = (
    filtered.groupby("Date")
    .agg(
        Total_Sales=("Sales", "sum"),
        Guest_Count=("Guest Count", "max")
    )
    .reset_index()
)

daily["APV"] = (
    daily["Total_Sales"]
    / daily["Guest_Count"].replace(0, pd.NA)
)

st.subheader("Daily Summary")
st.dataframe(
    daily,
    use_container_width=True
)

# 3. MONTHLY REPORT
st.header("3. Monthly Sales Report")

monthly_data = filtered.copy()

monthly_data["Month"] = (
    monthly_data["Date"]
    .dt.to_period("M")
    .astype(str)
)

# Each outlet separately
monthly_outlet = (
    monthly_data.groupby(
        ["Month", "Restaurant"],
        as_index=False
    )["Sales"]
    .sum()
)

# Count guests once per date
monthly_guests = (
    monthly_data.groupby("Date")["Guest Count"]
    .max()
    .reset_index()
)

monthly_guests["Month"] = (
    monthly_guests["Date"]
    .dt.to_period("M")
    .astype(str)
)

monthly_total = (
    monthly_data.groupby("Month")["Sales"]
    .sum()
    .reset_index(name="Total Sales")
)

guest_total = (
    monthly_guests.groupby("Month")["Guest Count"]
    .sum()
    .reset_index()
)

monthly_total = monthly_total.merge(
    guest_total,
    on="Month",
    how="left"
)

monthly_total["APV"] = (
    monthly_total["Total Sales"]
    / monthly_total["Guest Count"].replace(0, pd.NA)
)

st.subheader("Monthly Outlet-wise Sales")
st.dataframe(
    monthly_outlet,
    use_container_width=True
)

st.subheader("Monthly Totals and APV")
st.dataframe(
    monthly_total,
    use_container_width=True
)

# 4. DOWNLOAD EXCEL REPORT
st.header("4. Download Updated Excel")

output = BytesIO()

with pd.ExcelWriter(
    output,
    engine="openpyxl"
) as writer:

    data.to_excel(
        writer,
        sheet_name="Sales Database",
        index=False
    )

    outlet_report.to_excel(
        writer,
        sheet_name="Outlet Report",
        index=False
    )

    daily.to_excel(
        writer,
        sheet_name="Daily Summary",
        index=False
    )

    monthly_outlet.to_excel(
        writer,
        sheet_name="Monthly Outlets",
        index=False
    )

    monthly_total.to_excel(
        writer,
        sheet_name="Monthly Summary",
        index=False
    )

st.download_button(
    "Download Updated Flash Sales Report",
    data=output.getvalue(),
    file_name="Flash_Sales_Updated.xlsx",
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)

# Supabase connection test
import streamlit as st
from supabase import create_client

if st.sidebar.button("Test Supabase Connection"):
    try:
        supabase = create_client(
            st.secrets["supabase_url"],
            st.secrets["supabase_key"]
        )
        st.sidebar.success("Supabase connected successfully!")
    except Exception as e:
        st.sidebar.error(f"Connection failed: {e}")
