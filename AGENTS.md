# BBF302 Database Systems Term Project — BeeStrike

**BeeStrike**, İTÜ BBF 302E Database Systems dersi dönem projesi kapsamında geliştirilen amatör e-spor turnuva yönetim platformudur. Tek elemeli (single-elimination) turnuvalar, takım/kadro yönetimi, maç/fikstür (bracket) takibi, skor raporlama, sıralama ve istatistikleri kapsar.

## 1. Teknolojiler ve Mimari

- **Backend:** Python 3.10+, Flask 3 (Application Factory + Blueprint mimarisi)
- **Katman Ayrımı (Sistem / Uygulama — bkz. `docs/architecture.md`):**
  - `app/system/`: Tamamen Flask'sız Sistem çekirdeği.
    - `app/system/core/`: Tüm modüllerin paylaştığı ortak domain hataları (`errors.py`) ve varlık kontrolleri (`guards.py`).
    - `app/system/<modül>/`: Her ekip üyesinin kendi modülü için sorumluluk odaklı alt modüllerden oluşan paketi (`stats/` referans paket olarak bu yapıya geçirildi; diğer modüller kademeli olarak taşınır). Tüm veritabanı fonksiyonları açık `psycopg.Connection` alır.
  - `app/blueprints/`: Yalnızca HTTP / Jinja2 / RBAC katmanı (`routes.py`, büyüdüğünde `api.py` + `views.py`; henüz `app/system/` altına taşınmamış modüllerde geçici olarak `queries.py` yer alabilir).
- **Frontend:** Jinja2 şablonları + Tailwind CSS (CDN, `app/templates/base.html`)
- **Veritabanı:** PostgreSQL + `psycopg` 3 (`dict_row` factory)
- **SQL Politikası:** **Kesinlikle ORM kullanılmaz.** Tüm sorgular `psycopg` 3 üzerinden ham (raw) ve parametreli (`%s`) SQL olarak yazılır.
- **Auth & RBAC:** `app/blueprints/users/routes.py` içindeki `get_current_user`, `login_required`, `role_required` dekoratörleri (`Bearer` token veya `beestrike_session` cookie, 30 dk inaktivite süresi).
- **Dokümantasyon (Tek Kaynak):** `docs/` altındaki `architecture.md` (kod mimarisi) ve 5 modül dokümanı (`users.md`, `teams.md`, `tournaments.md`, `matches.md`, `stats.md`), Sistem düzeyindeki `BS-xxx` (Business Specification) ve `FR-xxx` (Functional Requirement) kurallarının güncel tek kaynağıdır (`docs.local/` altındaki eski PDF'lerden önceliklidir).

## 2. Proje Yapısı

```text
app/
  __init__.py          # create_app(), blueprint kayıtları
  db.py                # get_db(), query_all(), query_one(), execute(), request sonu commit/rollback
  system/              # Tamamen Flask'sız Sistem çekirdeği (domain + ham SQL)
    core/              # Ortak çekirdek: errors.py (DomainError hiyerarşisi), guards.py (ensure_*_exists)
    stats/             # Referans modül paketi (types, placements, history, rankings, players, dashboard)
  blueprints/          # Her ekip üyesi için bir HTTP/Jinja2 blueprint'i (routes.py veya api.py + views.py)
    users/             # / (prefix yok) — hesaplar, roller, oturumlar, oyuncu profilleri
    teams/             # /teams         — oyunlar, takımlar, kadrolar, katılım istekleri
    tournaments/       # /tournaments   — turnuvalar, kayıtlar, seed atamaları
    matches/           # /matches       — bracket, fikstür, skor girişi, sonuç raporları
    stats/             # /stats         — dereceler, sıralamalar, istatistikler, durum geçmişi
  templates/           # base.html, index.html ve blueprint şablonları
db/
  table-initializations/
    schema.sql         # 16 tablonun tek kaynak (source of truth) şeması + tablo bazlı dosyalar
  crud-*.sql           # Ders için ham SQL CRUD ve karmaşık sorgu demoları
  drop.sql             # Geliştirme ortamında tüm tabloları siler
  seed.py              # Faker ile deterministik (SEED=302) örnek veri üretici
docs/                  # architecture.md + tek kaynak modül dokümanları (users/teams/tournaments/matches/stats.md) + er_diagram.png
tests/                 # pytest test paketi (unit/, system/<modül>/, blueprints/<modül>/, conftest.py, factories.py)
config.py / run.py     # .env tabanlı konfigürasyon ve giriş noktası
```

## 3. Ekip Sahipliği ve 16 Tablo

| Alan (Blueprint) | Sorumlu | Tablolar |
| --- | --- | --- |
| `users` | Ömer Furkan Yürük | `users`, `roles`, `user_roles`, `user_sessions`, `player_profiles` |
| `teams` | Doğukan Duran | `games`, `teams`, `team_memberships`, `join_requests` |
| `tournaments` | Mehmet Raşit Arda | `tournaments`, `registrations` |
| `matches` | Muhammet Ahmet Saydam | `matches`, `result_reports` |
| `stats` | Emre Erbekin | `placement_tiers`, `placements`, `tournament_status_history` |

## 4. Temel Komutlar

```bash
# Kurulum
python -m venv .venv && pip install -r requirements.txt

# Veritabanı oluşturma, şema yükleme ve örnek veri
createdb beestrike
psql -d beestrike -f db/table-initializations/schema.sql
python db/seed.py

# Veritabanı sıfırlama (yalnızca geliştirme)
psql -d beestrike -f db/drop.sql

# Uygulamayı çalıştırma
flask --app run run --debug

# Testleri çalıştırma (ayrı *test* veritabanı, ör. beestrike_test)
pytest                 # tüm testler (unit + system + http)
pytest tests/unit      # yalnızca veritabanısız birim ve mimari testler
```

## 5. Kritik Kurallar (Özet)

- Tüm SQL sorguları ham ve parametreli (`%s`) olmalı; f-string / string birleştirme ile SQL oluşturma, şablonlara SQL koyma.
- `app/system/` altındaki çekirdek paketlere kesinlikle `flask`, `app.db` veya `app.blueprints` import etme; bağlantıyı açık `conn` parametresiyle al, ortak hatalar için `app/system/core/errors.py` ve ortak varlık kontrolleri için `app/system/core/guards.py` kullan.
- İş kuralları için `docs/<modül>.md` dosyalarındaki `BS-xxx` / `FR-xxx` tanımlarını tek kaynak olarak esas al.
- Şema değişikliği yapılacaksa `db/table-initializations/schema.sql` ile ilgili tablo dosyasını ve `db/seed.py` dosyasını uyumlu tut.
- `.env` ve `*.local.*` / `*.local/` dosyalarını asla commit etme.
- Detaylı kurallar için `.agents/rules/` altındaki modüler kural dosyalarına bak.
