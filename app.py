import sqlite3

from flask import Flask, redirect, render_template, request, url_for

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


@app.route("/barang/tambah", methods=["GET", "POST"])
def barang_tambah():
    error = None
    form = {}

    if request.method == "POST":
        form = request.form
        kode = form.get("kode", "").strip().upper()
        nama = form.get("nama", "").strip()
        kategori = form.get("kategori", "").strip()
        satuan = form.get("satuan", "").strip()

        try:
            harga_beli = int(form.get("harga_beli", ""))
            harga_jual = int(form.get("harga_jual", ""))
            stok = int(form.get("stok", ""))
            stok_minimum = int(form.get("stok_minimum", ""))
        except ValueError:
            harga_beli = None

        if not kode or not nama or not satuan:
            error = "Kode, nama, dan satuan wajib diisi."
        elif harga_beli is None:
            error = "Harga dan stok harus berupa angka bulat."
        elif min(harga_beli, harga_jual, stok, stok_minimum) < 0:
            error = "Harga dan stok tidak boleh negatif."
        else:
            conn = get_db()
            try:
                conn.execute(
                    """INSERT INTO barang
                       (kode, nama, kategori, satuan, harga_beli, harga_jual,
                        stok, stok_minimum)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (kode, nama, kategori, satuan, harga_beli, harga_jual,
                     stok, stok_minimum),
                )
                conn.commit()
            except sqlite3.IntegrityError:
                error = f"Kode barang '{kode}' sudah terdaftar."
            finally:
                conn.close()
            if error is None:
                return redirect(url_for("barang"))

    return render_template("barang_form.html", error=error, form=form)


if __name__ == "__main__":
    app.run(debug=True)