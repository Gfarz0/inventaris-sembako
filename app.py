import sqlite3
from datetime import date, datetime

from flask import Flask, abort, redirect, render_template, request, url_for

from database import get_db

app = Flask(__name__)

JUMLAH_BARIS = 5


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


def buat_nomor_nota(conn, awalan, tanggal):
    """Contoh hasil: BL-20261210-001 (BL = beli, JL = jual)."""
    kode_tanggal = tanggal.replace("-", "")
    pola = f"{awalan}-{kode_tanggal}-%"
    n = conn.execute(
        "SELECT COUNT(*) FROM nota WHERE no_nota LIKE ?", (pola,)
    ).fetchone()[0]
    return f"{awalan}-{kode_tanggal}-{n + 1:03d}"


def baris_dari_form(form):
    """Susun ulang isian baris barang supaya tidak hilang saat ada error."""
    ids = form.getlist("barang_id")
    jmls = form.getlist("jumlah")
    hrgs = form.getlist("harga")
    baris = []
    for i in range(JUMLAH_BARIS):
        baris.append({
            "barang_id": ids[i] if i < len(ids) else "",
            "jumlah": jmls[i] if i < len(jmls) else "",
            "harga": hrgs[i] if i < len(hrgs) else "",
        })
    return baris


def baca_item_nota(form, id_valid):
    """Baca dan periksa baris barang. Mengembalikan (item, pesan_error)."""
    item = []
    for bid, jml, hrg in zip(
        form.getlist("barang_id"), form.getlist("jumlah"), form.getlist("harga")
    ):
        if not bid:
            continue
        try:
            bid, jml, hrg = int(bid), int(jml), int(hrg)
        except ValueError:
            return [], "Jumlah dan harga harus berupa angka bulat."
        if bid not in id_valid:
            return [], "Barang yang dipilih tidak valid."
        if jml <= 0:
            return [], "Jumlah harus lebih dari 0."
        if hrg < 0:
            return [], "Harga tidak boleh negatif."
        item.append({
            "barang_id": bid, "jumlah": jml, "harga": hrg,
            "subtotal": jml * hrg,
        })
    if not item:
        return [], "Pilih minimal satu barang."
    return item, None


@app.route("/transaksi/beli", methods=["GET", "POST"])
def transaksi_beli():
    conn = get_db()
    daftar = conn.execute(
        "SELECT * FROM barang WHERE aktif = 1 ORDER BY nama"
    ).fetchall()
    id_valid = {b["id"] for b in daftar}
    error = None
    form = {}

    if request.method == "POST":
        form = request.form
        tanggal = form.get("tanggal", "").strip()
        mitra = form.get("mitra", "").strip()
        item, error = baca_item_nota(form, id_valid)

        if error is None and not mitra:
            error = "Nama supplier wajib diisi."
        if error is None:
            try:
                datetime.strptime(tanggal, "%Y-%m-%d")
            except ValueError:
                error = "Tanggal tidak valid."

        if error is None:
            try:
                with conn:
                    no_nota = buat_nomor_nota(conn, "BL", tanggal)
                    total = sum(i["subtotal"] for i in item)
                    cur = conn.execute(
                        """INSERT INTO nota (no_nota, jenis, tanggal, mitra, total)
                           VALUES (?, 'beli', ?, ?, ?)""",
                        (no_nota, tanggal, mitra, total),
                    )
                    nota_id = cur.lastrowid
                    for i in item:
                        conn.execute(
                            """INSERT INTO detail_nota
                               (nota_id, barang_id, jumlah, harga_satuan, subtotal)
                               VALUES (?, ?, ?, ?, ?)""",
                            (nota_id, i["barang_id"], i["jumlah"],
                             i["harga"], i["subtotal"]),
                        )
                        conn.execute(
                            "UPDATE barang SET stok = stok + ? WHERE id = ?",
                            (i["jumlah"], i["barang_id"]),
                        )
            except sqlite3.Error:
                error = "Nota gagal disimpan, silakan coba lagi."
            else:
                conn.close()
                return redirect(url_for("nota_detail", nota_id=nota_id))

    conn.close()
    return render_template(
        "transaksi_form.html",
        judul="Nota Pembelian (Barang Masuk)",
        label_mitra="Supplier / distributor",
        label_harga="Harga beli satuan (Rp)",
        daftar=daftar, error=error, form=form,
        baris=baris_dari_form(request.form),
        hari_ini=date.today().isoformat(),
    )


@app.route("/nota/<int:nota_id>")
def nota_detail(nota_id):
    conn = get_db()
    nota = conn.execute(
        "SELECT * FROM nota WHERE id = ?", (nota_id,)
    ).fetchone()
    if nota is None:
        conn.close()
        abort(404)
    detail = conn.execute(
        """SELECT d.*, b.kode, b.nama, b.satuan
           FROM detail_nota d JOIN barang b ON b.id = d.barang_id
           WHERE d.nota_id = ?""",
        (nota_id,),
    ).fetchall()
    conn.close()
    return render_template("nota_detail.html", nota=nota, detail=detail)


if __name__ == "__main__":
    app.run(debug=True)