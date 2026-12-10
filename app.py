from flask import Flask, redirect, render_template, url_for

from database import get_db

app = Flask(__name__)


@app.template_filter("rupiah")
def rupiah(nilai):
    return "Rp {:,}".format(nilai).replace(",", ".")


@app.route("/")
def index():
    return redirect(url_for("barang"))


@app.route("/barang")
def barang():
    conn = get_db()
    daftar = conn.execute(
        "SELECT * FROM barang WHERE aktif = 1 ORDER BY nama"
    ).fetchall()
    conn.close()
    return render_template("barang.html", daftar=daftar)


if __name__ == "__main__":
    app.run(debug=True)