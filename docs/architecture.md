---
comment: Bu doküman BeeStrike kod mimarisini ve katman ayrımını açıklar.
updated: 5.12.2026
checklist: []
changelog: ""
---
# Kod Mimarisi

Bu doküman, BeeStrike uygulamasının kod organizasyonunu, **Sistem / Uygulama** katman ayrımını, `app/system/core/` ortak çekirdeğini ve ekip üyelerinin kendi modüllerini geliştirirken izleyeceği standartları açıklar.

İş kuralları ve fonksiyonel gereksinimler için tek kaynak ilgili modül dokümanlarıdır:
[Users](users.md) · [Teams](teams.md) · [Tournaments](tournaments.md) · [Matches](matches.md) · [Stats](stats.md)

---

## 1. Temel İlke: Sistem ve Uygulama Ayrımı

BeeStrike dokümantasyonunda tanımlanan **Sistem** ve **Uygulama** ayrımı kod tabanına birebir yansıtılır:

- **Sistem Katmanı (`app/system/`):** İş kurallarını, alan değişmezlerini (*invariants*), ortak domain hatalarını ve ham parametreli SQL sorgularını barındırır. **Tamamen Flask'sızdır** — HTTP istekleri, çerezler, JSON biçimlendirme veya Jinja2 şablonları hakkında hiçbir bilgi taşımaz.
- **Uygulama Katmanı (`app/blueprints/`, `app/templates/`, `app/db.py`, `app/__init__.py`):** Flask tabanlı web/HTTP katmanıdır. Kimlik doğrulama ve rol denetimi (RBAC), istek parametrelerinin ayrıştırılması, veritabanı bağlantısının açılıp kapatılması, domain hatalarının HTTP durum kodlarına veya form mesajlarına çevrilmesi ve yanıtın (JSON / Jinja2 HTML) üretilmesi bu katmanın sorumluluğundadır.

```mermaid
flowchart LR
    Client["İstemci / Tarayıcı"] --> BP["app/blueprints/<modül>/\n(HTTP, RBAC, Jinja2 / JSON)"]
    BP --> DBHelper["app/db.py\n(get_db / commit / rollback)"]
    BP --> SysMod["app/system/<modül>/\n(İş kuralları + Ham SQL)"]
    SysMod --> Core["app/system/core/\n(errors, guards)"]
    SysMod --> PG[("PostgreSQL\n(psycopg 3)")]
```

Bu ayrımın sağladığı başlıca avantajlar:
1. **Bağımsız test edilebilirlik:** İş kuralları ve SQL sorguları HTTP sunucusu veya Flask request context'i olmadan doğrudan `psycopg.Connection` ile test edilebilir.
2. **Yeniden kullanım:** Aynı çekirdek fonksiyonları Flask route'larından, CLI araçlarından, seed betiklerinden veya diğer sistem paketlerinden çağrılabilir.
3. **Net ekip sınırları:** Her ekip üyesi kendi `app/system/<modül>/` paketi ile `app/blueprints/<modül>/` klasörünün sahibidir; ortak kod yalnızca `app/system/core/` altında toplanır.

---

## 2. Dizin ve Paket Yapısı

```text
app/
  __init__.py                  # Application factory (create_app), blueprint kayıtları
  db.py                        # İstek bazlı psycopg 3 bağlantısı (get_db, close_db)
  system/                      # Tamamen Flask'sız Sistem çekirdeği
    __init__.py
    core/                      # Tüm modüllerin paylaştığı ortak çekirdek
      __init__.py              # Ortak dışa aktarım cephesi
      errors.py                # Ortak DomainError hiyerarşisi
      guards.py                # Ortak varlık kontrolleri (ensure_*_exists)
    stats/                     # Referans modül paketi (Emre Erbekin)
      __init__.py              # Paketin tek dışa aktarım cephesi (facade)
      types.py                 # TypedDict dönüş tipleri
      placements.py            # Derece/ödül hesaplama ve turnuva tamamlama
      history.py               # Durum geçmişi ve geçmiş turnuvalar
      rankings.py              # Oyun bazlı sıralama, takım istatistikleri, head-to-head
      players.py               # Oyuncu kariyer istatistikleri ve turnuva geçmişi
      dashboard.py             # Admin / Organizatör kontrol paneli
    # users/, teams/, tournaments/, matches/ paketleri aynı yapıyla eklenir
  blueprints/                  # Yalnızca HTTP / Jinja2 / RBAC katmanı
    users/                     # / (prefix yok) — auth/RBAC dekoratörleri + users route'ları
    teams/                     # /teams
    tournaments/               # /tournaments
    matches/                   # /matches
    stats/                     # /stats — routes.py (app.system.stats kullanır)
  templates/                   # base.html (Tailwind CDN) ve Jinja2 şablonları
db/
  table-initializations/       # schema.sql (15 tablo tek kaynak) + tablo bazlı dosyalar
  crud-*.sql                   # Ders kapsamındaki ham SQL CRUD & karmaşık sorgu demoları
  drop.sql                     # Geliştirme sıfırlama betiği
  seed.py                      # Faker ile deterministik (SEED=302) örnek veri üretici
tests/
  conftest.py                  # TEST_DATABASE_URL güvenlik kilidi, şema kurulumu, db_conn & clean_db
  factories.py                 # Minimal ham SQL test verisi yardımcıları
  unit/                        # Veritabanısız birim ve mimari (AST) testleri
  system/<modül>/              # Transaction rollback izolasyonlu Sistem çekirdeği testleri
  blueprints/<modül>/          # TRUNCATE izolasyonlu Flask HTTP & RBAC testleri
docs/
  architecture.md              # Bu doküman
  users.md / teams.md / tournaments.md / matches.md / stats.md
  er_diagram.png               # Milestone 2 ER diyagramı
```

> **Geçiş Durumu:** `stats` modülü `app/system/stats/` paket mimarisine geçirilmiş referans modüldür. Henüz taşınmamış diğer modüllerde geçici olarak `app/blueprints/<modül>/queries.py` dosyası veya doğrudan route içi sorgular bulunabilir; tüm modüller kademeli olarak `app/system/<modül>/` yapısına taşınacaktır.

---

## 3. Ortak Çekirdek: `app/system/core/`

`app/system/core/` paketi, birden fazla modülün ortaklaşa kullandığı, iş alanına özgü ancak tek bir modüle ait olmayan yapı taşlarını içerir:

### 3.1. Domain Hata Hiyerarşisi (`app/system/core/errors.py`)

Sistem katmanı hiçbir zaman HTTP durum kodu döndürmez; bunun yerine anlamlı domain hataları fırlatır. Blueprint katmanı `DomainError` yakalayarak uygun HTTP durum koduna (veya web formunda kullanıcı mesajına) çevirir:

| Hata Sınıfı | Kullanım Amacı | HTTP Karşılığı |
| :--- | :--- | :---: |
| `ValidationError` | Alan biçimi, aralık, tip veya yapısal girdi ihlali | `400` |
| `AuthenticationError` | Kimlik bilgisi veya oturum doğrulama başarısızlığı | `401` |
| `AuthorizationError` | Oturumu açık aktörün gerekli role veya sahipliğe sahip olmaması | `403` |
| `NotFoundError` | İstenen varlığın (kullanıcı, takım, oyun, turnuva vb.) bulunamaması | `404` |
| `ConflictError` | Benzersizlik (unique) kısıtı çakışması | `409` |
| `BusinessRuleError` | Durum geçişi veya iş değişmezi ihlali (ör. eksik maç, son admin) | `409` |

### 3.2. Ortak Varlık Kontrolleri (`app/system/core/guards.py`)

Birçok modül işlem öncesinde hedef varlığın varlığını doğrulamaya ihtiyaç duyar. Tekrarı önlemek için ortak guard fonksiyonları `guards.py` içinde toplanır:
- `ensure_user_exists(conn, user_id)`
- `ensure_game_exists(conn, game_id)`
- `ensure_team_exists(conn, team_id)`
- `ensure_tournament_exists(conn, tournament_id)`

**`core/` paketi kuralı:** Bir yardımcı fonksiyon yalnızca **en az iki farklı modül** tarafından ortak kullanılacaksa `app/system/core/` altına eklenmelidir. Tek bir modüle özgü yardımcı fonksiyonlar ilgili `app/system/<modül>/` paketi içinde kalır.

---

## 4. Sistem Paketleri: `app/system/<modül>/`

Her ekip üyesi kendi modülü için `app/system/` altında bir Python paketi açar ve büyüyen mantığı tek bir devasa dosya yerine sorumluluk odaklı alt modüllere böler (ör. `app/system/stats/` içindeki `types.py`, `placements.py`, `history.py`, `rankings.py`, `players.py`, `dashboard.py`).

### Zorunlu Kurallar
1. **Flask ve Web Bağımsızlığı:** `app/system/` altındaki hiçbir dosya `flask`, `app.db` veya `app.blueprints` import edemez.
2. **Açık Bağlantı (`conn`) Parametresi:** Veritabanına erişen her fonksiyon ilk parametre olarak `conn: psycopg.Connection[Any]` alır (`dict_row` factory ile açılmış bağlantı).
3. **Ham ve Parametreli SQL (ORM Yok):** Tüm sorgular `psycopg` 3 üzerinden `%s` placeholder'ları ile ham SQL olarak yazılır; f-string veya string birleştirme ile SQL oluşturulamaz.
4. **Atomik İşlemler ve Kilitleme:** Birden fazla satır veya tabloyu etkileyen yazma işlemleri (ve TOCTOU koruması gerektiren kontrol+yazma akışları) `with conn.transaction():` bloğu içinde ve gerektiğinde `SELECT ... FOR UPDATE` satır kilidiyle yürütülür.
5. **Paket Cephesi (`__init__.py`):** Paketin kamuya açık fonksiyonları ve dönüş tipleri `__init__.py` içinde `__all__` ile dışa aktarılır; böylece blueprint katmanı alt dosya isimlerine bağımlı olmadan doğrudan `from app.system import stats as stats_system` şeklinde çalışır.
6. **Modüller Arası Çağrılar:** Bir sistem paketi başka bir alanın kuralına ihtiyaç duyduğunda (ör. kullanıcı devre dışı bırakılırken takım ve turnuva etkileri), ilgili diğer `app/system/<modül>` paketinin fonksiyonlarını aynı açık `conn` üzerinden çağırarak tek bir atomik transaction içinde birleştirebilir.

---

## 5. Blueprint (HTTP / Jinja2) Katmanı: `app/blueprints/<modül>/`

Blueprint katmanı ince (*thin*) tutulur ve iş kuralı veya ham SQL barındırmaz:

- **Küçük/orta modüller:** Tek `routes.py` yeterlidir.
- **Büyüyen modüller (JSON API + Jinja2 sayfaları birlikteyse):** `api.py` (JSON uçları) ve `views.py` (Jinja2 şablon uçları) şeklinde ayrılabilir; ikisi de aynı `app/system/<modül>/` çekirdeğini çağırır.
- **Kimlik Doğrulama & RBAC:** Tüm modüller yeni oturum mekanizması yazmak yerine `app/blueprints/users/routes.py` içindeki `get_current_user`, `login_required` ve `role_required(*roles)` yardımcılarını kullanır.
- **Bağlantı ve Transaction Yaşam Döngüsü:** Blueprint fonksiyonları `app.db.get_db()` ile istek bağlantısını alır ve sistem fonksiyonuna iletir. `app/db.py` içindeki `close_db` başarılı istek sonunda `commit()`, işlenmemiş hatada `rollback()` yapar. Sistem fonksiyonlarındaki `with conn.transaction():` blokları `psycopg` 3 tarafından otomatik olarak iç içe `SAVEPOINT` olarak yönetilir.
- **Şablon Kuralı:** `app/templates/` altındaki Jinja2 şablonlarında asla SQL sorgusu veya doğrudan veritabanı çağrısı bulunmaz.

---

## 6. Yeni Bir Modülü `app/system/` Yapısına Taşıma Adımları

Kendi modülünü bu mimariye taşımak isteyen ekip üyeleri şu adımları izler:

1. `app/system/<modül>/` klasörünü aç; `types.py`, sorumluluk bazlı alt modüller ve dışa aktarım için `__init__.py` oluştur.
2. Tüm iş mantığını ve ham parametreli SQL sorgularını bu pakete taşı; `get_db()` yerine açık `conn` parametresi kullan.
3. Hataları `app.system.core.errors` sınıflarına, tekrar eden varlık kontrollerini `app.system.core.guards` fonksiyonlarına bağla.
4. `app/blueprints/<modül>/routes.py` dosyasını yalnızca girdi doğrulama, RBAC dekoratörleri, `app.system.<modül>` çağrıları ve `DomainError` eşlemesi yapacak şekilde sadeleştir; eski `queries.py` dosyasını kaldır.
5. `app/system/<modül>/` altında `flask` veya `app.db` import'u kalmadığını ve fonksiyonların hem doğrudan `psycopg.Connection` ile hem de Flask `test_client` üzerinden çalıştığını doğrula.

---

## 7. Test Mimarisi (`tests/`)

Testler `pytest` ile çalışır ve `app/` dizin yapısını birebir aynalar:

- **`tests/unit/` (`@pytest.mark.unit`):** Veritabanı gerektirmez. `test_architecture.py` tüm `app/system/**/*.py` dosyalarının Flask'sız olduğunu (AST ile) ve şablonlarda SQL bulunmadığını otomatik doğrular.
- **`tests/system/<modül>/` (`@pytest.mark.system`):** `db_conn` fixture'ı ile ayrı test veritabanında (`TEST_DATABASE_URL`, ör. `beestrike_test`) çalışır. Her test dış bir transaction açar ve bitişte `rollback()` yapar (içerideki `with conn.transaction():` çağrıları `SAVEPOINT` olarak çalışır).
- **`tests/blueprints/<modül>/` (`@pytest.mark.http`):** `clean_db` + `client` fixture'ları ile gerçek Flask `commit()` / `close_db()` yaşam döngüsünü ve RBAC kurallarını test eder; her test öncesi ve sonrası `roles` korunarak diğer tablolar `TRUNCATE` edilir.
- **Güvenlik Kilidi:** `tests/conftest.py`, hedef veritabanı adında `test` geçmiyorsa çalışmayı reddeder; oturum başında şemayı (`db/drop.sql` + `db/table-initializations/schema.sql`) otomatik yükler.

```bash
pytest                # Tüm testler (unit + system + http)
pytest tests/unit     # Yalnızca veritabanısız birim ve mimari testler
pytest -m system      # Yalnızca Sistem çekirdeği DB testleri
pytest -m http        # Yalnızca Flask blueprint HTTP/RBAC testleri
```
