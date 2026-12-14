import sqlite3
import os
from datetime import date, datetime

from flask import Flask, abort, redirect, render_template, request, url_for

from database import get_db, init_db
from config import DEBUG, SECRET_KEY

app = Flask(__name__)

if len(SECRET_KEY) < 32:
    raise RuntimeError(
        "SECRET_KEY belum diatur atau terlalu pendek. Lihat .env.example."
    )
app.secret_key = SECRET_KEY
init_db()

JUMLAH_BARIS = 5

KONFIG = {
    "beli": {
        "awalan": "BL",
        "judul": "Nota Pembelian (Barang Masuk)",
        "label_mitra": "Supplier / distributor",
        "label_harga": "Harga beli satuan (Rp) - kosongkan untuk memakai harga beli di data barang",
        "pesan_mitra": "Nama supplier wajib diisi.",
        "kolom_harga": "harga_beli",
    },
    "jual": {
        "awalan": "JL",
        "judul": "Nota Penjualan (Barang Keluar)",
        "label_mitra": "Asal pembeli (nama toko / warung / ruko)",
        "label_harga": "Harga jual satuan (Rp) - kosongkan untuk memakai harga jual di data barang",
        "pesan_mitra": "Asal pembeli wajib diisi.",
        "kolom_harga": "harga_jual",
    },
}


class StokTidakCukup(Exception):
    """Dilempar saat jumlah yang dijual melebihi stok."""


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
def dashboard():
    conn = get_db()

    ringkas = conn.execute(
        """SELECT COUNT(*) AS jenis,
                  COALESCE(SUM(CASE WHEN stok = 0 THEN 1 ELSE 0 END), 0) AS habis,
                  COALESCE(SUM(CASE WHEN stok > 0 AND stok <= stok_minimum
                                    THEN 1 ELSE 0 END), 0) AS menipis,
                  COALESCE(SUM(stok * harga_beli), 0) AS nilai
           FROM barang WHERE aktif = 1"""
    ).fetchone()

    hari_ini = date.today().isoformat()
    bulan_ini = hari_ini[:7]
    penjualan = conn.execute(
        """SELECT COALESCE(SUM(CASE WHEN tanggal = ? THEN total END), 0) AS hari_ini,
                  COALESCE(SUM(CASE WHEN substr(tanggal, 1, 7) = ? THEN total END), 0)
                      AS bulan_ini
           FROM nota WHERE jenis = 'jual'""",
        (hari_ini, bulan_ini),
    ).fetchone()

    peringatan = conn.execute(
        """SELECT kode, nama, satuan, stok, stok_minimum FROM barang
           WHERE aktif = 1 AND stok <= stok_minimum
           ORDER BY stok, nama"""
    ).fetchall()

    grafik = conn.execute(
        """SELECT nama, stok, stok_minimum FROM barang
           WHERE aktif = 1 ORDER BY stok DESC, nama"""
    ).fetchall()
    conn.close()

    stok_maks = max([g["stok"] for g in grafik], default=0) or 1
    return render_template(
        "dashboard.html", ringkas=ringkas, penjualan=penjualan,
        peringatan=peringatan, grafik=grafik, stok_maks=stok_maks,
    )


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


def baca_item_nota(form, barang_map, kolom_harga):
    """Baca dan periksa baris barang. Mengembalikan (item, pesan_error)."""
    item = []
    for bid, jml, hrg in zip(
        form.getlist("barang_id"), form.getlist("jumlah"), form.getlist("harga")
    ):
        if not bid:
            continue
        try:
            bid = int(bid)
            jml = int(jml)
            hrg = int(hrg) if hrg.strip() else None
        except ValueError:
            return [], "Jumlah dan harga harus berupa angka bulat."
        if bid not in barang_map:
            return [], "Barang yang dipilih tidak valid."
        if jml <= 0:
            return [], "Jumlah harus lebih dari 0."
        if hrg is None:
            hrg = barang_map[bid][kolom_harga]
        if hrg < 0:
            return [], "Harga tidak boleh negatif."
        item.append({
            "barang_id": bid, "jumlah": jml, "harga": hrg,
            "subtotal": jml * hrg,
        })
    if not item:
        return [], "Pilih minimal satu barang."
    return item, None


def simpan_nota(conn, jenis, tanggal, mitra, item):
    """Simpan nota, detail, dan perubahan stok dalam SATU transaksi."""
    awalan = KONFIG[jenis]["awalan"]
    with conn:
        # Kunci database selama pengecekan dan penyimpanan.
        conn.execute("BEGIN IMMEDIATE")

        if jenis == "jual":
            kebutuhan = {}
            for i in item:
                kebutuhan[i["barang_id"]] = (
                    kebutuhan.get(i["barang_id"], 0) + i["jumlah"]
                )
            for bid, qty in kebutuhan.items():
                row = conn.execute(
                    "SELECT nama, stok FROM barang WHERE id = ?", (bid,)
                ).fetchone()
                if row["stok"] < qty:
                    raise StokTidakCukup(
                        f"Stok {row['nama']} tidak cukup: "
                        f"tersedia {row['stok']}, diminta {qty}."
                    )

        no_nota = buat_nomor_nota(conn, awalan, tanggal)
        total = sum(i["subtotal"] for i in item)
        cur = conn.execute(
            """INSERT INTO nota (no_nota, jenis, tanggal, mitra, total)
               VALUES (?, ?, ?, ?, ?)""",
            (no_nota, jenis, tanggal, mitra, total),
        )
        nota_id = cur.lastrowid

        for i in item:
            conn.execute(
                """INSERT INTO detail_nota
                   (nota_id, barang_id, jumlah, harga_satuan, subtotal)
                   VALUES (?, ?, ?, ?, ?)""",
                (nota_id, i["barang_id"], i["jumlah"], i["harga"], i["subtotal"]),
            )
            perubahan = i["jumlah"] if jenis == "beli" else -i["jumlah"]
            conn.execute(
                "UPDATE barang SET stok = stok + ? WHERE id = ?",
                (perubahan, i["barang_id"]),
            )
    return nota_id


def proses_transaksi(jenis):
    konf = KONFIG[jenis]
    conn = get_db()
    daftar = conn.execute(
        "SELECT * FROM barang WHERE aktif = 1 ORDER BY nama"
    ).fetchall()
    barang_map = {b["id"]: b for b in daftar}
    error = None
    form = {}

    if request.method == "POST":
        form = request.form
        tanggal = form.get("tanggal", "").strip()
        mitra = form.get("mitra", "").strip()
        item, error = baca_item_nota(form, barang_map, konf["kolom_harga"])

        if error is None and not mitra:
            error = konf["pesan_mitra"]
        if error is None:
            try:
                datetime.strptime(tanggal, "%Y-%m-%d")
            except ValueError:
                error = "Tanggal tidak valid."

        if error is None:
            try:
                nota_id = simpan_nota(conn, jenis, tanggal, mitra, item)
            except StokTidakCukup as e:
                error = str(e)
            except sqlite3.Error:
                error = "Nota gagal disimpan, silakan coba lagi."
            else:
                conn.close()
                return redirect(url_for("nota_detail", nota_id=nota_id))

    conn.close()
    return render_template(
        "transaksi_form.html",
        judul=konf["judul"],
        label_mitra=konf["label_mitra"],
        label_harga=konf["label_harga"],
        daftar=daftar, error=error, form=form,
        baris=baris_dari_form(request.form),
        hari_ini=date.today().isoformat(),
    )


@app.route("/transaksi/beli", methods=["GET", "POST"])
def transaksi_beli():
    return proses_transaksi("beli")


@app.route("/transaksi/jual", methods=["GET", "POST"])
def transaksi_jual():
    return proses_transaksi("jual")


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


@app.route("/riwayat")
def riwayat():
    jenis = request.args.get("jenis", "")
    dari = request.args.get("dari", "").strip()
    sampai = request.args.get("sampai", "").strip()
    error = None

    if jenis not in ("", "beli", "jual"):
        jenis = ""
    for nilai in (dari, sampai):
        if nilai:
            try:
                datetime.strptime(nilai, "%Y-%m-%d")
            except ValueError:
                error = "Format tanggal tidak valid, filter tanggal diabaikan."
    if error:
        dari = sampai = ""

    # Bagian query di bawah hanya berisi teks tetap; semua nilai dari pengguna dimasukkan lewat tanda tanya (?) agar aman dari SQL injection.
    kondisi_tanggal = []
    params_tanggal = []
    if dari:
        kondisi_tanggal.append("tanggal >= ?")
        params_tanggal.append(dari)
    if sampai:
        kondisi_tanggal.append("tanggal <= ?")
        params_tanggal.append(sampai)
    where_tanggal = "".join(" AND " + k for k in kondisi_tanggal)

    conn = get_db()
    baris_rekap = conn.execute(
        "SELECT jenis, COUNT(*) AS jumlah_nota, COALESCE(SUM(total), 0) AS total "
        "FROM nota WHERE 1 = 1" + where_tanggal + " GROUP BY jenis",
        params_tanggal,
    ).fetchall()

    rekap = {
        "beli": {"jumlah_nota": 0, "total": 0},
        "jual": {"jumlah_nota": 0, "total": 0},
    }
    for r in baris_rekap:
        rekap[r["jenis"]] = {"jumlah_nota": r["jumlah_nota"], "total": r["total"]}
    selisih = rekap["jual"]["total"] - rekap["beli"]["total"]

    where_daftar = "WHERE 1 = 1" + where_tanggal
    params_daftar = list(params_tanggal)
    if jenis:
        where_daftar += " AND jenis = ?"
        params_daftar.append(jenis)
    daftar = conn.execute(
        "SELECT * FROM nota " + where_daftar + " ORDER BY tanggal DESC, id DESC",
        params_daftar,
    ).fetchall()
    conn.close()

    return render_template(
        "riwayat.html", daftar=daftar, rekap=rekap, selisih=selisih,
        jenis=jenis, dari=dari, sampai=sampai, error=error,
    )


if __name__ == "__main__":
    app.run(host=os.environ.get("APP_HOST", "127.0.0.1"), port=5000, debug=DEBUG)