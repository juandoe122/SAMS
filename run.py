from app import create_app

app = create_app()

if __name__ == "__main__":
    # debug=True hanya untuk pengembangan lokal, jangan dipakai di produksi.
    app.run(debug=True)