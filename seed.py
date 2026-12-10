import getpass

from werkzeug.security import generate_password_hash

from database import get_db, init_db

# (kode, nama, kategori, satuan, harga_beli, harga_jual, stok, stok_minimum)
# Harga hanya contoh, boleh kamu ganti dengan harga sebenarnya.
BARANG = [
    ("BR-001", "Beras Premium 5 kg", "Beras", "karung", 62000, 68000, 40, 10),
    ("BR-002", "Beras Medium 25 kg", "Beras", "karung", 290000, 315000, 15, 5),
    ("MG-001", "Minyak Goreng 1 L", "Minyak", "pouch", 16000, 18000, 60, 20),
    ("MG-002", "Minyak Goreng 2 L", "Minyak", "pouch", 31000, 34000, 8, 10),
    ("GL-001", "Gula Pasir 1 kg", "Gula", "pak", 15500, 17500, 50, 15),
    ("TP-001", "Tepung Terigu 1 kg", "Tepung", "pak", 10500, 12000, 30, 10),
    ("MI-001", "Mie Instan Goreng", "Mie", "dus", 105000, 115000, 20, 5),
    ("MI-002", "Mie Instan Kuah", "Mie", "dus", 100000, 110000, 0, 5),
    ("TL-001", "Telur Ayam 30 butir", "Telur", "tray", 52000, 58000, 12, 5),
    ("SK-001", "Susu Kental Manis", "Susu", "kaleng", 11000, 12500, 36, 12),
]

AKUN = [("admin", "admin"), ("staf", "user")]


def minta_password(username):
    while True:
        pw = getpass.getpass(f"Password untuk akun '{username}' (min. 8 karakter): ")
        if len(pw) < 8:
            print("Terlalu pendek, ulangi.")
            continue
        ulang = getpass.getpass("Ketik ulang password: ")
        if pw != ulang:
            print("Tidak sama, ulangi.")
            continue
        return pw


def seed():
    init_db()
    conn = get_db()

    for b in BARANG:
        conn.execute(
            """INSERT OR IGNORE INTO barang
               (kode, nama, kategori, satuan, harga_beli, harga_jual, stok, stok_minimum)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            b,
        )

    for username, role in AKUN:
        ada = conn.execute(
            "SELECT 1 FROM users WHERE username = ?", (username,)
        ).fetchone()
        if ada:
            print(f"Akun '{username}' sudah ada, dilewati.")
            continue
        pw = minta_password(username)
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, generate_password_hash(pw), role),
        )

    conn.commit()
    conn.close()
    print("Data contoh dan akun berhasil dibuat.")


if __name__ == "__main__":
    seed()