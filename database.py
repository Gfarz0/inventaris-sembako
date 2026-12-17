import os
import sqlite3

DATABASE = os.environ.get("DATABASE_PATH", "inventaris.db")


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = get_db()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
        aktif INTEGER NOT NULL DEFAULT 1
    );

    CREATE TABLE IF NOT EXISTS barang (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kode TEXT NOT NULL UNIQUE,
        nama TEXT NOT NULL,
        kategori TEXT,
        satuan TEXT NOT NULL,
        harga_beli INTEGER NOT NULL DEFAULT 0 CHECK (harga_beli >= 0),
        harga_jual INTEGER NOT NULL DEFAULT 0 CHECK (harga_jual >= 0),
        stok INTEGER NOT NULL DEFAULT 0 CHECK (stok >= 0),
        stok_minimum INTEGER NOT NULL DEFAULT 5,
        aktif INTEGER NOT NULL DEFAULT 1
    );

    CREATE TABLE IF NOT EXISTS nota (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        no_nota TEXT NOT NULL UNIQUE,
        jenis TEXT NOT NULL CHECK (jenis IN ('beli', 'jual')),
        tanggal TEXT NOT NULL,
        mitra TEXT,
        total INTEGER NOT NULL DEFAULT 0,
        user_id INTEGER REFERENCES users(id)
    );

    CREATE TABLE IF NOT EXISTS detail_nota (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nota_id INTEGER NOT NULL REFERENCES nota(id),
        barang_id INTEGER NOT NULL REFERENCES barang(id),
        jumlah INTEGER NOT NULL CHECK (jumlah > 0),
        harga_satuan INTEGER NOT NULL,
        subtotal INTEGER NOT NULL
    );

    CREATE TABLE IF NOT EXISTS log_aktivitas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        waktu TEXT NOT NULL,
        user_id INTEGER REFERENCES users(id),
        username TEXT,
        aksi TEXT NOT NULL,
        keterangan TEXT
    );
    """)
    conn.commit()
    conn.close()


if __name__ == "__main__":
    init_db()
    print("Database dan tabel berhasil dibuat.")