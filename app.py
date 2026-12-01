import math
import sqlite3
from pathlib import Path

from flask import Flask, flash, redirect, render_template, request, url_for

app = Flask(__name__)
app.secret_key = "local-learning-key-change-before-deployment"

DATABASE = Path(__file__).with_name("finance.db")
CATEGORIES = ["Food", "Transport", "Bills", "Shopping", "Salary", "Other"]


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
                category TEXT NOT NULL DEFAULT 'Other'
            )
        """)

        columns = connection.execute(
            "PRAGMA table_info(transactions)"
        ).fetchall()

        if not any(column["name"] == "category" for column in columns):
            connection.execute(
                "ALTER TABLE transactions "
                "ADD COLUMN category TEXT NOT NULL DEFAULT 'Other'"
            )


def get_transaction(transaction_id):
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT id, description, amount, type, category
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

    return {
        "description": description,
        "amount": amount,
        "type": transaction_type,
        "category": category,
    }, None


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
                INSERT INTO transactions (description, amount, type, category)
                VALUES (?, ?, ?, ?)
                """,
                (
                    transaction["description"],
                    transaction["amount"],
                    transaction["type"],
                    transaction["category"],
                ),
            )

        flash("Transaction added successfully.", "success")
        return redirect(url_for("home"))

    with get_connection() as connection:
        transactions = connection.execute(
            """
            SELECT id, description, amount, type, category
            FROM transactions
            ORDER BY id DESC
            """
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

    balance = totals["income"] - totals["expenses"]

    return render_template(
        "index.html",
        transactions=transactions,
        income=totals["income"],
        expenses=totals["expenses"],
        balance=balance,
        categories=CATEGORIES,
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
                SET description = ?, amount = ?, type = ?, category = ?
                WHERE id = ?
                """,
                (
                    updated_transaction["description"],
                    updated_transaction["amount"],
                    updated_transaction["type"],
                    updated_transaction["category"],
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


if __name__ == "__main__":
    create_tables()
    app.run(debug=True)