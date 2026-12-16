import csv
import io
import math
import sqlite3
from datetime import date, datetime
from pathlib import Path

from flask import (
    Flask,
    flash,
    make_response,
    redirect,
    render_template,
    request,
    url_for,
)

app = Flask(__name__)
app.secret_key = "local-learning-key-change-before-deployment"

DATABASE = Path(__file__).with_name("finance.db")
CATEGORIES = ["Food", "Transport", "Bills", "Shopping", "Salary", "Other"]
EXPENSE_CATEGORIES = [
    category for category in CATEGORIES if category != "Salary"
]
TRANSACTIONS_PER_PAGE = 10


def get_connection():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    return connection


def create_tables():
    with get_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                description TEXT NOT NULL,
                amount REAL NOT NULL,
                type TEXT NOT NULL CHECK (type IN ('income', 'expense')),
                category TEXT NOT NULL DEFAULT 'Other',
                transaction_date TEXT NOT NULL DEFAULT ''
            )
        """)

        columns = connection.execute(
            "PRAGMA table_info(transactions)"
        ).fetchall()
        column_names = [column["name"] for column in columns]

        if "category" not in column_names:
            connection.execute(
                "ALTER TABLE transactions "
                "ADD COLUMN category TEXT NOT NULL DEFAULT 'Other'"
            )

        if "transaction_date" not in column_names:
            connection.execute(
                "ALTER TABLE transactions "
                "ADD COLUMN transaction_date TEXT NOT NULL DEFAULT ''"
            )

        connection.execute(
            """
            UPDATE transactions
            SET transaction_date = ?
            WHERE transaction_date = '' OR transaction_date IS NULL
            """,
            (date.today().isoformat(),),
        )


def create_budgets_table():
    with get_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS budgets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                month TEXT NOT NULL,
                category TEXT NOT NULL,
                amount REAL NOT NULL CHECK (amount > 0),
                UNIQUE (month, category)
            )
        """)


def get_transaction(transaction_id):
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT id, description, amount, type, category, transaction_date
            FROM transactions
            WHERE id = ?
            """,
            (transaction_id,),
        ).fetchone()


def validate_transaction_form():
    description = request.form.get("description", "").strip()
    amount_text = request.form.get("amount", "").strip()
    transaction_type = request.form.get("type", "")
    category = request.form.get("category", "")
    transaction_date = request.form.get("transaction_date", "").strip()

    if not description:
        return None, "Please enter a description."

    try:
        amount = float(amount_text)
    except ValueError:
        return None, "Please enter a valid amount, such as 25 or 25.50."

    if not math.isfinite(amount) or amount <= 0:
        return None, "The amount must be greater than zero."

    if transaction_type not in ("income", "expense"):
        return None, "Please choose income or expense."

    if category not in CATEGORIES:
        return None, "Please choose a valid category."

    try:
        parsed_date = datetime.strptime(transaction_date, "%Y-%m-%d").date()
        transaction_date = parsed_date.isoformat()
    except ValueError:
        return None, "Please choose a valid transaction date."

    return {
        "description": description,
        "amount": amount,
        "type": transaction_type,
        "category": category,
        "transaction_date": transaction_date,
    }, None


def clean_filter_date(value, label):
    if not value:
        return ""

    try:
        parsed_date = datetime.strptime(value, "%Y-%m-%d").date()
        return parsed_date.isoformat()
    except ValueError:
        flash(f"Please enter a valid {label} date.", "error")
        return ""


def safe_csv_text(value):
    """Protect text cells from being treated as spreadsheet formulas."""
    text = str(value)

    if text.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text

    return text


@app.route("/", methods=["GET", "POST"])
def home():
    if request.method == "POST":
        transaction, error = validate_transaction_form()

        if error:
            flash(error, "error")
            return redirect(url_for("home"))

        with get_connection() as connection:
            connection.execute(
                """
                INSERT INTO transactions
                    (description, amount, type, category, transaction_date)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    transaction["description"],
                    transaction["amount"],
                    transaction["type"],
                    transaction["category"],
                    transaction["transaction_date"],
                ),
            )

        flash("Transaction added successfully.", "success")
        return redirect(url_for("home"))

    selected_type = request.args.get("type", "all")
    if selected_type not in ("all", "income", "expense"):
        selected_type = "all"

    selected_category = request.args.get("category", "all")
    if selected_category not in ["all"] + CATEGORIES:
        selected_category = "all"

    start_date = clean_filter_date(
        request.args.get("start_date", "").strip(),
        "start",
    )
    end_date = clean_filter_date(
        request.args.get("end_date", "").strip(),
        "end",
    )

    if start_date and end_date and start_date > end_date:
        flash("The start date must be before or equal to the end date.", "error")
        start_date = ""
        end_date = ""

    search_term = request.args.get("search", "").strip()[:100]

    current_month = date.today().strftime("%Y-%m")
    budget_month = request.args.get("budget_month", current_month).strip()

    try:
        parsed_budget_month = datetime.strptime(budget_month, "%Y-%m")
        if parsed_budget_month.strftime("%Y-%m") != budget_month:
            raise ValueError
    except ValueError:
        flash("Please choose a valid budget month.", "error")
        budget_month = current_month

    conditions = []
    parameters = []

    if selected_type != "all":
        conditions.append("type = ?")
        parameters.append(selected_type)

    if selected_category != "all":
        conditions.append("category = ?")
        parameters.append(selected_category)

    if start_date:
        conditions.append("transaction_date >= ?")
        parameters.append(start_date)

    if end_date:
        conditions.append("transaction_date <= ?")
        parameters.append(end_date)

    if search_term:
        conditions.append("description LIKE ? COLLATE NOCASE")
        parameters.append(f"%{search_term}%")

    where_clause = ""
    if conditions:
        where_clause = " WHERE " + " AND ".join(conditions)

    try:
        page = int(request.args.get("page", "1"))
    except ValueError:
        page = 1

    page = max(page, 1)
    offset = (page - 1) * TRANSACTIONS_PER_PAGE

    with get_connection() as connection:
        count_result = connection.execute(
            "SELECT COUNT(*) AS total FROM transactions" + where_clause,
            parameters,
        ).fetchone()
        total_count = count_result["total"]

        total_pages = max(
            1,
            (total_count + TRANSACTIONS_PER_PAGE - 1)
            // TRANSACTIONS_PER_PAGE,
        )
        page = min(page, total_pages)
        offset = (page - 1) * TRANSACTIONS_PER_PAGE

        transactions = connection.execute(
            """
            SELECT id, description, amount, type, category, transaction_date
            FROM transactions
            """
            + where_clause
            + """
            ORDER BY transaction_date DESC, id DESC
            LIMIT ? OFFSET ?
            """,
            parameters + [TRANSACTIONS_PER_PAGE, offset],
        ).fetchall()

        totals = connection.execute(
            """
            SELECT
                COALESCE(
                    SUM(CASE WHEN type = 'income' THEN amount ELSE 0 END), 0
                ) AS income,
                COALESCE(
                    SUM(CASE WHEN type = 'expense' THEN amount ELSE 0 END), 0
                ) AS expenses
            FROM transactions
            """
        ).fetchone()

        category_totals = connection.execute(
            """
            SELECT category, SUM(amount) AS total
            FROM transactions
            WHERE type = 'expense'
            GROUP BY category
            ORDER BY total DESC, category ASC
            """
        ).fetchall()

        budgets = connection.execute(
            """
            SELECT
                budgets.category,
                budgets.amount AS budget,
                COALESCE(SUM(transactions.amount), 0) AS spent
            FROM budgets
            LEFT JOIN transactions
                ON transactions.category = budgets.category
                AND transactions.type = 'expense'
                AND substr(transactions.transaction_date, 1, 7) = budgets.month
            WHERE budgets.month = ?
            GROUP BY budgets.category, budgets.amount
            ORDER BY budgets.category
            """,
            (budget_month,),
        ).fetchall()

        monthly_spending = connection.execute(
            """
            SELECT COALESCE(SUM(amount), 0) AS total
            FROM transactions
            WHERE type = 'expense'
              AND substr(transaction_date, 1, 7) = ?
            """,
            (budget_month,),
        ).fetchone()["total"]

    balance = totals["income"] - totals["expenses"]
    first_item = offset + 1 if total_count else 0
    last_item = min(offset + TRANSACTIONS_PER_PAGE, total_count)

    return render_template(
        "index.html",
        transactions=transactions,
        income=totals["income"],
        expenses=totals["expenses"],
        balance=balance,
        category_totals=category_totals,
        chart_labels=[row["category"] for row in category_totals],
        chart_values=[row["total"] for row in category_totals],
        categories=CATEGORIES,
        expense_categories=EXPENSE_CATEGORIES,
        budgets=budgets,
        budget_month=budget_month,
        monthly_spending=monthly_spending,
        today=date.today().isoformat(),
        selected_type=selected_type,
        selected_category=selected_category,
        start_date=start_date,
        end_date=end_date,
        search_term=search_term,
        page=page,
        total_pages=total_pages,
        total_count=total_count,
        first_item=first_item,
        last_item=last_item,
    )


@app.route("/monthly-report")
def monthly_report():
    with get_connection() as connection:
        monthly_totals = connection.execute(
            """
            SELECT
                substr(transaction_date, 1, 7) AS month,
                SUM(CASE WHEN type = 'income' THEN amount ELSE 0 END) AS income,
                SUM(CASE WHEN type = 'expense' THEN amount ELSE 0 END) AS expenses
            FROM transactions
            GROUP BY substr(transaction_date, 1, 7)
            ORDER BY month
            """
        ).fetchall()

    return render_template(
        "monthly_report.html",
        monthly_totals=monthly_totals,
        month_labels=[row["month"] for row in monthly_totals],
        income_values=[row["income"] for row in monthly_totals],
        expense_values=[row["expenses"] for row in monthly_totals],
    )


@app.route("/edit/<int:transaction_id>", methods=["GET", "POST"])
def edit_transaction(transaction_id):
    transaction = get_transaction(transaction_id)

    if transaction is None:
        flash("That transaction was not found.", "error")
        return redirect(url_for("home"))

    if request.method == "POST":
        updated_transaction, error = validate_transaction_form()

        if error:
            flash(error, "error")
            return redirect(
                url_for("edit_transaction", transaction_id=transaction_id)
            )

        with get_connection() as connection:
            connection.execute(
                """
                UPDATE transactions
                SET description = ?,
                    amount = ?,
                    type = ?,
                    category = ?,
                    transaction_date = ?
                WHERE id = ?
                """,
                (
                    updated_transaction["description"],
                    updated_transaction["amount"],
                    updated_transaction["type"],
                    updated_transaction["category"],
                    updated_transaction["transaction_date"],
                    transaction_id,
                ),
            )

        flash("Transaction updated successfully.", "success")
        return redirect(url_for("home"))

    return render_template(
        "edit.html",
        transaction=transaction,
        categories=CATEGORIES,
    )


@app.route("/delete/<int:transaction_id>", methods=["POST"])
def delete_transaction(transaction_id):
    with get_connection() as connection:
        cursor = connection.execute(
            "DELETE FROM transactions WHERE id = ?",
            (transaction_id,),
        )

    if cursor.rowcount == 1:
        flash("Transaction deleted.", "success")
    else:
        flash("That transaction was not found.", "error")

    return redirect(url_for("home"))


@app.route("/export")
def export_csv():
    with get_connection() as connection:
        transactions = connection.execute(
            """
            SELECT id, description, amount, type, category, transaction_date
            FROM transactions
            ORDER BY transaction_date DESC, id DESC
            """
        ).fetchall()

    output = io.StringIO(newline="")
    writer = csv.writer(output)

    writer.writerow([
        "ID",
        "Description",
        "Amount",
        "Type",
        "Category",
        "Date",
    ])

    for transaction in transactions:
        writer.writerow([
            transaction["id"],
            safe_csv_text(transaction["description"]),
            transaction["amount"],
            transaction["type"],
            transaction["category"],
            transaction["transaction_date"],
        ])

    response = make_response("\ufeff" + output.getvalue())
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = (
        "attachment; filename=transactions.csv"
    )
    return response


@app.route("/import", methods=["POST"])
def import_csv():
    uploaded_file = request.files.get("csv_file")

    if uploaded_file is None or uploaded_file.filename == "":
        flash("Choose a CSV file to import.", "error")
        return redirect(url_for("home"))

    if not uploaded_file.filename.lower().endswith(".csv"):
        flash("Please choose a file ending in .csv.", "error")
        return redirect(url_for("home"))

    try:
        file_text = uploaded_file.stream.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        flash("The file must use UTF-8 text encoding.", "error")
        return redirect(url_for("home"))

    reader = csv.DictReader(io.StringIO(file_text))

    if not reader.fieldnames:
        flash("The CSV file is empty or has no column headings.", "error")
        return redirect(url_for("home"))

    headings = {
        heading.strip().lower()
        for heading in reader.fieldnames
        if heading
    }
    required_headings = {
        "description",
        "amount",
        "type",
        "category",
        "date",
    }

    if not required_headings.issubset(headings):
        flash(
            "The CSV must have Description, Amount, Type, Category, and Date columns.",
            "error",
        )
        return redirect(url_for("home"))

    rows_to_import = []

    for row_number, row in enumerate(reader, start=2):
        clean_row = {
            (key or "").strip().lower(): value
            for key, value in row.items()
            if key is not None
        }

        if not any((value or "").strip() for value in clean_row.values()):
            continue

        description = (clean_row.get("description") or "").strip()
        amount_text = (clean_row.get("amount") or "").strip()
        transaction_type = (clean_row.get("type") or "").strip().lower()
        category = (clean_row.get("category") or "").strip()
        transaction_date = (clean_row.get("date") or "").strip()

        if not description:
            flash(f"Row {row_number}: description is missing.", "error")
            return redirect(url_for("home"))

        try:
            amount = float(amount_text)
        except ValueError:
            flash(f"Row {row_number}: amount must be a number.", "error")
            return redirect(url_for("home"))

        if not math.isfinite(amount) or amount <= 0:
            flash(f"Row {row_number}: amount must be greater than zero.", "error")
            return redirect(url_for("home"))

        if transaction_type not in ("income", "expense"):
            flash(
                f"Row {row_number}: type must be income or expense.",
                "error",
            )
            return redirect(url_for("home"))

        if category not in CATEGORIES:
            flash(f"Row {row_number}: category is not recognized.", "error")
            return redirect(url_for("home"))

        try:
            parsed_date = datetime.strptime(
                transaction_date,
                "%Y-%m-%d",
            ).date()
            transaction_date = parsed_date.isoformat()
        except ValueError:
            flash(
                f"Row {row_number}: date must use the YYYY-MM-DD format.",
                "error",
            )
            return redirect(url_for("home"))

        rows_to_import.append(
            (description, amount, transaction_type, category, transaction_date)
        )

    if not rows_to_import:
        flash("The CSV file has no transactions to import.", "error")
        return redirect(url_for("home"))

    with get_connection() as connection:
        connection.executemany(
            """
            INSERT INTO transactions
                (description, amount, type, category, transaction_date)
            VALUES (?, ?, ?, ?, ?)
            """,
            rows_to_import,
        )

    flash(f"Imported {len(rows_to_import)} transactions.", "success")
    return redirect(url_for("home"))


@app.route("/budgets", methods=["POST"])
def save_budget():
    budget_month = request.form.get("budget_month", "").strip()
    category = request.form.get("category", "").strip()
    amount_text = request.form.get("amount", "").strip()

    try:
        parsed_month = datetime.strptime(budget_month, "%Y-%m")
        if parsed_month.strftime("%Y-%m") != budget_month:
            raise ValueError
    except ValueError:
        flash("Please choose a valid budget month.", "error")
        return redirect(url_for("home"))

    if category not in EXPENSE_CATEGORIES:
        flash("Please choose a valid expense category.", "error")
        return redirect(url_for("home", budget_month=budget_month))

    try:
        amount = float(amount_text)
    except ValueError:
        flash("Enter a valid budget amount.", "error")
        return redirect(url_for("home", budget_month=budget_month))

    if not math.isfinite(amount) or amount <= 0:
        flash("The budget amount must be greater than zero.", "error")
        return redirect(url_for("home", budget_month=budget_month))

    with get_connection() as connection:
        result = connection.execute(
            """
            UPDATE budgets
            SET amount = ?
            WHERE month = ? AND category = ?
            """,
            (amount, budget_month, category),
        )

        if result.rowcount == 0:
            connection.execute(
                """
                INSERT INTO budgets (month, category, amount)
                VALUES (?, ?, ?)
                """,
                (budget_month, category, amount),
            )

    flash(f"Budget saved for {category}.", "success")
    return redirect(url_for("home", budget_month=budget_month))


if __name__ == "__main__":
    create_tables()
    create_budgets_table()
    app.run(debug=True)