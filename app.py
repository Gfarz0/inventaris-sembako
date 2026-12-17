import os
import re
import sqlite3
from datetime import date, datetime, timedelta
from functools import wraps

from flask import (Flask, abort, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from config import DEBUG, SECRET_KEY
from database import get_db, init_db

app = Flask(__name__)

if len(SECRET_KEY) < 32:
    raise RuntimeError(
        "SECRET_KEY belum diatur atau terlalu pendek. Lihat .env.example."
    )
app.secret_key = SECRET_KEY
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
)
init_db()

JUMLAH_BARIS = 5
USERNAME_POLA = re.compile(r"^[A-Za-z0-9_]{3,30}$")

# RBAC: hak akses setiap role ditulis di SATU tempat ini (least privilege).
IZIN = {
    "admin": {"lihat", "kelola_barang", "buat_nota", "kelola_user"},
    "user": {"lihat"},
}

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

# Hash palsu: waktu pengecekan sama, baik username ada maupun tidak.
HASH_PALSU = generate_password_hash("kata-sandi-palsu-tidak-dipakai")


class StokTidakCukup(Exception):
    """Dilempar saat jumlah yang dijual melebihi stok."""


# ---------------------------------------------------------------- keamanan

def punya_izin(izin):
    return g.user is not None and izin in IZIN.get(g.user["role"], set())


def catat_log(aksi, keterangan="", username=None, user_id=None):
    """Simpan jejak aktivitas (siapa, kapan, melakukan apa)."""
    if getattr(g, "user", None):
        user_id = g.user["id"]
        username = g.user["username"]
    conn = get_db()
    conn.execute(
        """INSERT INTO log_aktivitas (waktu, user_id, username, aksi, keterangan)
           VALUES (?, ?, ?, ?, ?)""",
        (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), user_id,
         (username or "")[:50] or None, aksi, keterangan),
    )
    conn.commit()
    conn.close()


def butuh_izin(izin):
    """Dekorator otorisasi: tolak (403) kalau role tidak punya izin."""
    def dekorator(fungsi):
        @wraps(fungsi)
        def pembungkus(*args, **kwargs):
            if not punya_izin(izin):
                catat_log(
                    "AKSES_DITOLAK",
                    f"{request.method} {request.path} (butuh izin: {izin})",
                )
                abort(403)
            return fungsi(*args, **kwargs)
        return pembungkus
    return dekorator


@app.context_processor
def sisipkan_helper():
    return {"punya_izin": punya_izin}


@app.before_request
def wajib_login():
    """Dijalankan sebelum SETIAP permintaan: semua halaman wajib login."""
    g.user = None
    if request.endpoint in ("login", "static"):
        return

    user_id = session.get("user_id")
    if user_id is not None:
        conn = get_db()
        g.user = conn.execute(
            "SELECT id, username, role FROM users WHERE id = ? AND aktif = 1",
            (user_id,),
        ).fetchone()
        conn.close()

    if g.user is None:
        session.clear()
        return redirect(url_for("login"))


@app.after_request
def header_keamanan(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.errorhandler(403)
def error_403(e):
    return render_template(
        "error.html", kode=403,
        pesan="Anda tidak memiliki izin untuk membuka halaman atau melakukan aksi ini.",
    ), 403


@app.errorhandler(404)
def error_404(e):
    return render_template(
        "error.html", kode=404, pesan="Halaman tidak ditemukan."
    ), 404


@app.template_filter("rupiah")
def rupiah(nilai):
    return "Rp {:,}".format(nilai).replace(",", ".")


# --------------------------------------------------------- login dan logout

@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute(
            "SELECT id, password_hash FROM users WHERE username = ? AND aktif = 1",
            (username,),
        ).fetchone()
        conn.close()

        hash_dicek = user["password_hash"] if user else HASH_PALSU
        cocok = check_password_hash(hash_dicek, password)

        if user and cocok:
            session.clear()
            session["user_id"] = user["id"]
            session.permanent = True
            catat_log("LOGIN_BERHASIL", username=username, user_id=user["id"])
            return redirect(url_for("dashboard"))

        catat_log("LOGIN_GAGAL", f"username dicoba: {username[:50]}")
        error = "Username atau password salah."

    return render_template("login.html", error=error)


@app.route("/logout", methods=["POST"])
def logout():
    catat_log("LOGOUT")
    session.clear()
    return redirect(url_for("login"))


# ------------------------------------------------------------------ barang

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

    stok_maks = max([x["stok"] for x in grafik], default=0) or 1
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
@butuh_izin("kelola_barang")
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
                catat_log("BARANG_TAMBAH", data["kode"])
                return redirect(url_for("barang"))

    return render_template(
        "barang_form.html", mode="tambah", judul="Tambah Barang",
        error=error, form=form,
    )


@app.route("/barang/<int:barang_id>/ubah", methods=["GET", "POST"])
@butuh_izin("kelola_barang")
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
            catat_log("BARANG_UBAH", b["kode"])
            return redirect(url_for("barang"))

    conn.close()
    return render_template(
        "barang_form.html", mode="ubah", judul="Ubah Barang",
        error=error, form=form, kode_tetap=b["kode"], stok_sekarang=b["stok"],
    )


@app.route("/barang/<int:barang_id>/nonaktif", methods=["POST"])
@butuh_izin("kelola_barang")
def barang_nonaktif(barang_id):
    conn = get_db()
    b = conn.execute(
        "SELECT kode FROM barang WHERE id = ?", (barang_id,)
    ).fetchone()
    if b is None:
        conn.close()
        abort(404)
    conn.execute("UPDATE barang SET aktif = 0 WHERE id = ?", (barang_id,))
    conn.commit()
    conn.close()
    catat_log("BARANG_NONAKTIF", b["kode"])
    return redirect(url_for("barang"))


# -------------------------------------------------------------------- nota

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


def simpan_nota(conn, jenis, tanggal, mitra, item, user_id):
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
            """INSERT INTO nota (no_nota, jenis, tanggal, mitra, total, user_id)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (no_nota, jenis, tanggal, mitra, total, user_id),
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
    return nota_id, no_nota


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
                nota_id, no_nota = simpan_nota(
                    conn, jenis, tanggal, mitra, item, g.user["id"]
                )
            except StokTidakCukup as e:
                error = str(e)
            except sqlite3.Error:
                error = "Nota gagal disimpan, silakan coba lagi."
            else:
                conn.close()
                catat_log("NOTA_" + jenis.upper(), no_nota)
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
@butuh_izin("buat_nota")
def transaksi_beli():
    return proses_transaksi("beli")


@app.route("/transaksi/jual", methods=["GET", "POST"])
@butuh_izin("buat_nota")
def transaksi_jual():
    return proses_transaksi("jual")


@app.route("/nota/<int:nota_id>")
def nota_detail(nota_id):
    conn = get_db()
    nota = conn.execute(
        """SELECT n.*, u.username AS pembuat
           FROM nota n LEFT JOIN users u ON u.id = n.user_id
           WHERE n.id = ?""",
        (nota_id,),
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

    # Bagian query di bawah hanya berisi teks tetap; semua nilai dari
    # pengguna dimasukkan lewat tanda tanya (?) agar aman dari SQL injection.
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


# ------------------------------------------------------------------- admin

@app.route("/admin", methods=["GET", "POST"])
@butuh_izin("kelola_user")
def admin():
    error = None
    sukses = None
    form = {}
    conn = get_db()

    if request.method == "POST":
        form = request.form
        username = form.get("username", "").strip()
        password = form.get("password", "")
        role = form.get("role", "")
        if not USERNAME_POLA.match(username):
            error = "Username 3-30 karakter: huruf, angka, atau garis bawah."
        elif len(password) < 8:
            error = "Password minimal 8 karakter."
        elif role not in IZIN:
            error = "Role tidak valid."
        else:
            try:
                conn.execute(
                    "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                    (username, generate_password_hash(password), role),
                )
                conn.commit()
                catat_log("USER_TAMBAH", f"{username} ({role})")
                sukses = f"Akun '{username}' berhasil dibuat."
                form = {}
            except sqlite3.IntegrityError:
                error = f"Username '{username}' sudah dipakai."

    users = conn.execute(
        "SELECT id, username, role, aktif FROM users ORDER BY username"
    ).fetchall()
    log = conn.execute(
        "SELECT * FROM log_aktivitas ORDER BY id DESC LIMIT 100"
    ).fetchall()
    conn.close()
    return render_template(
        "admin.html", users=users, log=log, error=error, sukses=sukses,
        form=form, daftar_role=sorted(IZIN),
    )


@app.route("/admin/user/<int:user_id>/nonaktif", methods=["POST"])
@butuh_izin("kelola_user")
def user_nonaktif(user_id):
    if user_id == g.user["id"]:
        abort(400)  # admin tidak boleh menonaktifkan akunnya sendiri
    conn = get_db()
    u = conn.execute(
        "SELECT username FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    if u is None:
        conn.close()
        abort(404)
    conn.execute("UPDATE users SET aktif = 0 WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()
    catat_log("USER_NONAKTIF", u["username"])
    return redirect(url_for("admin"))


if __name__ == "__main__":
    app.run(host=os.environ.get("APP_HOST", "127.0.0.1"), port=5000, debug=DEBUG)