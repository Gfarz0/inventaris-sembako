import sqlite3

from flask import Flask, abort, redirect, render_template, request, url_for

from database import get_db

app = Flask(__name__)


@app.template_filter("rupiah")
def rupiah(nilai):
    return "Rp {:,}".format(nilai).replace(",", ".")


def validasi_barang(form, baru):
    """Baca dan periksa isian form barang. Mengembalikan (data, pesan_error)."""
    data = {
        "kode": form.get("kode", "").strip().upper(),
        "nama": form.get("nama", "").strip(),
        "kategori": form.get("kategori", "").strip(),
        "satuan": form.get("satuan", "").strip(),
    }
    if not data["nama"] or not data["satuan"] or (baru and not data["kode"]):
        return data, "Kode, nama, dan satuan wajib diisi."

    try:
        data["harga_beli"] = int(form.get("harga_beli", ""))
        data["harga_jual"] = int(form.get("harga_jual", ""))
        data["stok_minimum"] = int(form.get("stok_minimum", ""))
        if baru:
            data["stok"] = int(form.get("stok", ""))
    except ValueError:
        return data, "Harga dan stok harus berupa angka bulat."

    angka = [data[k] for k in ("harga_beli", "harga_jual", "stok_minimum", "stok")
             if k in data]
    if min(angka) < 0:
        return data, "Harga dan stok tidak boleh negatif."
    return data, None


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
        data, error = validasi_barang(form, baru=True)
        if error is None:
            conn = get_db()
            try:
                conn.execute(
                    """INSERT INTO barang
                       (kode, nama, kategori, satuan, harga_beli, harga_jual,
                        stok, stok_minimum)
                       VALUES (:kode, :nama, :kategori, :satuan, :harga_beli,
                               :harga_jual, :stok, :stok_minimum)""",
                    data,
                )
                conn.commit()
            except sqlite3.IntegrityError:
                error = f"Kode barang '{data['kode']}' sudah terdaftar."
            finally:
                conn.close()
            if error is None:
                return redirect(url_for("barang"))

    return render_template(
        "barang_form.html", mode="tambah", judul="Tambah Barang",
        error=error, form=form,
    )


@app.route("/barang/<int:barang_id>/ubah", methods=["GET", "POST"])
def barang_ubah(barang_id):
    conn = get_db()
    b = conn.execute(
        "SELECT * FROM barang WHERE id = ? AND aktif = 1", (barang_id,)
    ).fetchone()
    if b is None:
        conn.close()
        abort(404)

    error = None
    form = dict(b)

    if request.method == "POST":
        form = request.form
        data, error = validasi_barang(form, baru=False)
        if error is None:
            data["id"] = barang_id
            conn.execute(
                """UPDATE barang SET nama = :nama, kategori = :kategori,
                   satuan = :satuan, harga_beli = :harga_beli,
                   harga_jual = :harga_jual, stok_minimum = :stok_minimum
                   WHERE id = :id""",
                data,
            )
            conn.commit()
            conn.close()
            return redirect(url_for("barang"))

    conn.close()
    return render_template(
        "barang_form.html", mode="ubah", judul="Ubah Barang",
        error=error, form=form, kode_tetap=b["kode"], stok_sekarang=b["stok"],
    )


@app.route("/barang/<int:barang_id>/nonaktif", methods=["POST"])
def barang_nonaktif(barang_id):
    conn = get_db()
    conn.execute("UPDATE barang SET aktif = 0 WHERE id = ?", (barang_id,))
    conn.commit()
    conn.close()
    return redirect(url_for("barang"))


if __name__ == "__main__":
    app.run(debug=True)