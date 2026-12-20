---
comment: Bu doküman Teams modülünü kapsar.
updated: 20.12.2026
checklist: []
changelog: ["5.12.2026: Dökümantasyon oluşturuldu.","16.12.2026: BS-013 ve FR-011 'aynı anda en fazla bir beklemede istek' olarak güncellendi; FR-014 hesap devre dışı bırakmada devam eden turnuva ve çok üyeli takım kenar durumları kesinleştirildi.","20.12.2026: BS-010 ayrılma zamanı kuralı 'katılım zamanından önce olamaz' olacak şekilde netleştirildi."]
---
# Teams

Bu doküman, BeeStrike platformunun **Teams** modülü için tek kaynak niteliğinde sistem dokümantasyonudur. Modül kapsamında oyun kataloğu, takımlar, kadro üyelikleri ve kadro geçmişi, kaptanlık yönetimi, takımın dağıtılması ve takımlara katılım istekleri tanımlanır.

**Sistem** ve **Uygulama** kavramları ile terminoloji (*kullanıcı* ve *misafir* ayrımı, ana roller `'player'`, `'admin'`, `'organizer'` ve örtük **Kaptan** rolü) [Users](users.md) dokümanındaki tanımlarla aynıdır. Bu dokümanda doğrudan veritabanı şema tasarımı veya uygulama implementasyon ayrıntıları yer almaz.

Dokümandaki kurallar ve gereksinimler iki ayrı kod ailesiyle sınıflandırılır:

- **Business Specification (`BS-xxx`):** *"Bu nedir?"* ve *"Sistemde hangi kurallar her zaman geçerlidir?"* sorularını yanıtlar. İş alanından doğan kavramları, varlıkları, özellikleri, durum tanımlarını, ilişkileri ve yapısal değişmezleri (*invariants*) tanımlar.
- **Functional Requirement (`FR-xxx`):** *"Sistem neyi, kim için, hangi koşullarda ve nasıl yapar?"* sorusunu yanıtlar. Aktörlerin (misafir, kullanıcı, kaptan, admin) veya sistemin kendisinin tetiklediği işlemleri, ön koşulları, iş akışlarını ve ortaya çıkan etkileri tanımlar.

Bu dokümandaki `BS-xxx` ve `FR-xxx` kodları Teams modülüne özgüdür ve önceki taslak/teklif dokümanlarındaki ilgili maddelerin güncel ve tek kaynağıdır.

---

## Oyunlar (Games)

Platformda kurulan tüm takımlar ve düzenlenen tüm turnuvalar, sistemin desteklediği bir oyuna bağlıdır.

Oyunlara ilişkin iş spesifikasyonları:

- **BS-001 (Oyun Kavramı ve Özellikleri):** Bir oyun, platformda desteklenen yarışma disiplinini temsil eder ve aşağıdaki özelliklere sahiptir:
  - **Oyun Adı:** Zorunlu, en fazla 80 karakter uzunluğunda ve büyük/küçük harf duyarsız olarak sistem genelinde benzersizdir.
  - **Tür:** Opsiyonel, en fazla 40 karakter uzunluğunda oyun kategorisi bilgisidir (ör. Taktiksel FPS, MOBA, Dövüş).
  - **Takım Büyüklüğü:** Zorunlu, 1 ile 10 arasında bir tam sayıdır. O oyunda bir aktif takımın kadrosunda aynı anda bulunabilecek maksimum oyuncu sayısını ve turnuva kaydı için gereken tam kadro sayısını belirler.
  - **Oluşturulma Zamanı:** Oyunun kataloğa eklendiği zaman bilgisidir.
- **BS-002 (Oyun Kullanım Koruma Kuralı):** Kendisine bağlı herhangi bir takım (aktif veya dağıtılmış) veya herhangi bir turnuva (durumu ne olursa olsun) bulunan bir oyun sistemden silinemez.

Oyun kataloğuna ilişkin fonksiyonel gereksinimler:

- **FR-001 (Oyun Kataloğunu Görüntüleme):** Misafirler dahil herkes sistemde desteklenen oyunları ad, tür ve takım büyüklüğü bilgileriyle görüntüleyebilir.
- **FR-002 (Oyun Ekleme):** Yalnızca aktif bir **Admin** sisteme yeni oyun ekleyebilir; diğer rollerin istekleri yetkisiz olarak reddedilir. Sistem, oyun adının benzersizliğini ve takım büyüklüğünün geçerli aralıkta (1–10) olduğunu doğrular (BS-001).
- **FR-003 (Oyun Düzenleme):** Yalnızca aktif bir **Admin** mevcut bir oyunun bilgilerini güncelleyebilir; diğer rollerin istekleri yetkisiz olarak reddedilir. Sistem ad benzersizliğini korur; ayrıca:
  - O oyuna ait tamamlanmamış ve iptal edilmemiş herhangi bir turnuva bulunduğu sürece takım büyüklüğünün değiştirilmesine (artırılmasına veya azaltılmasına) izin verilmez.
  - Takım büyüklüğü hiçbir zaman o oyundaki herhangi bir aktif takımın güncel kadro sayısının altına düşürülemez.
- **FR-004 (Oyun Silme):** Yalnızca aktif bir **Admin** bir oyunu silebilir; diğer rollerin istekleri yetkisiz olarak reddedilir. Sistem, BS-002 uyarınca oyunu kullanan hiçbir takım ve hiçbir turnuva bulunmadığını doğrular; aksi halde silme işlemini reddeder.

---

## Takımlar (Teams)

Takım, oyuncuların belirli bir oyun kapsamında bir araya gelerek turnuvalara katıldığı organizasyonel birimdir.

### Takımın Özellikleri ve Yapısal Kuralları

- **BS-003 (Oyuna Bağlılık):** Her takım her zaman sisteme kayıtlı tam olarak bir oyun için oluşturulur. Bir takım oluşturulduktan sonra bağlı olduğu oyun değiştirilemez.
- **BS-004 (Takım Özellikleri):** Her takım aşağıdaki temel özelliklere sahiptir:
  - **Takım Adı:** Zorunlu, en fazla 60 karakter uzunluğundadır.
  - **Kısaltma (Tag):** Zorunlu, 2 ile 6 karakter uzunluğundadır.
  - **Bağlı Olduğu Oyun:** Takımın yarıştığı desteklenen oyun (BS-003).
  - **Kaptan:** Takıma liderlik eden kullanıcı (BS-008).
  - **Durum ve Zaman Bilgisi:** Takımın aktif veya dağıtılmış durumu ile oluşturulma/dağıtılma zamanları (BS-006).
- **BS-005 (Aktif Takımlarda Ad ve Kısaltma Benzersizliği):** Bir oyun içinde takım adı ve kısaltması (tag) **yalnızca aktif takımlar** arasında büyük/küçük harf duyarsız olarak benzersizdir. Bir takım dağıtıldığında tarihsel kaydı korunur, ancak adı ve kısaltması boşa çıkar; aynı oyun için aynı ad veya kısaltmayla yeni bir aktif takım kurulabilir.
- **BS-006 (Aktif ve Dağıtılmış Takım):** Her takım iki durumdan birinde bulunur: **aktif** veya **dağıtılmış**.
  - **Aktif takım:** Üye kabul edebilen, kadro yönetebilen ve turnuvalara kayıt olabilen takımdır. Yeni oluşturulan her takım varsayılan olarak aktiftir.
  - **Dağıtılmış takım:** Faaliyeti sona ermiş, yeni üye veya katılım isteği alamayan, turnuvalara kayıt olamayan; ancak geçmiş maçları, sonuçları ve kadro tarihçesi görünür kalmaya devam eden takımdır.
  - Sistem, her takımın oluşturulma zamanını ve yalnızca dağıtılmış takımların dağıtılma zamanını tutar; aktif bir takımın dağıtılma zamanı bulunmaz.
- **BS-007 (Takım Silme Yasağı):** Takımlar hiçbir koşulda fiziksel olarak silinmez. Dağıtma işlemi yalnızca takımın durumunu günceller; böylece geçmiş turnuva kayıtları, maç sonuçları, sıralamalar, istatistikler ve kadro tarihçesi bütünlüğünü koruyarak sistemde kalır.
- **BS-008 (Takım Kaptanı):** Her takımın her zaman tam olarak bir kaptanı bulunur. Aktif bir takımın kaptanı, aynı zamanda o takımın aktif bir kadro üyesi olmak zorundadır. Kaptanlık ayrı bir kalıcı rol değil, takım bağlamından türeyen örtük bir roldür.
- **BS-009 (Kadro Sınırı ve Oyun Başına Tek Aktif Takım):**
  - Bir aktif takımın güncel kadrosundaki aktif üye sayısı, bağlı olduğu oyunun takım büyüklüğünü (BS-001) hiçbir zaman aşamaz.
  - Bir oyuncu, aynı oyun için aynı anda en fazla **bir** aktif takımda yer alabilir. Farklı oyunlarda birden fazla aktif takımda yer alması (veya kaptanlık yapması) mümkündür.

### Kadro Üyeliği ve Tarihçe

- **BS-010 (Kadro Üyeliği ve Dönem Takibi):** Sistem, bir oyuncunun bir takıma her girişini ve çıkışını ayrı bir üyelik dönemi olarak kaydeder. Her üyelik dönemi şu bilgileri taşır:
  - İlgili takım ve oyuncu,
  - Katılım zamanı,
  - Ayrılma zamanı (aktif üyeliklerde boştur; ayrılma gerçekleştiğinde katılım zamanından önce olamaz),
  - Ayrılma nedeni (aktif üyeliklerde boştur; ayrılma gerçekleştiğinde ayrılma zamanıyla birlikte zorunludur — çıkarılma [kaptan tarafından veya kullanıcının hesabının devre dışı bırakılmasıyla] veya takımın dağıtılması).
- **BS-011 (Üyelik Tekilliği ve Yeniden Katılım):** Bir oyuncu aynı takımın aktif kadrosunda aynı anda birden fazla kez bulunamaz. Ancak geçmişte ayrıldığı bir takıma şartları sağladığında yeniden katılabilir; önceki tüm dönemler kadro tarihçesinde saklanmaya devam eder.

### Katılım İstekleri (Join Requests)

- **BS-012 (Katılım İsteği ve Özellikleri):** Katılım isteği, bir oyuncunun aktif bir takıma katılmak için kaptanın onayına sunduğu başvurudur. Her katılım isteği şu bilgileri taşır:
  - Hedef takım ve başvuran oyuncu,
  - İsteğe bağlı başvuru mesajı (en fazla 300 karakter),
  - Durum: **beklemede**, **kabul edildi** veya **reddedildi** (yeni istekler varsayılan olarak beklemede açılır),
  - Oluşturulma zamanı,
  - Kararı veren yetkili ve karar zamanı (istek beklemedeyken karar zamanı boştur; sonuçlandığında karar zamanı zorunludur).
- **BS-013 (Katılım İsteği Tekilliği):** Bir oyuncu, aynı takıma **aynı anda en fazla bir beklemede** katılım isteği gönderebilir. Önceki bir istek reddedildiğinde veya oyuncu takımdan ayrılıp yeniden katılmak istediğinde (BS-011), diğer ön koşullar sağlanıyorsa yeni bir katılım isteği oluşturabilir.
- **BS-014 (Eşzamanlılık ve TOCTOU Koruması):** Kadro kapasitesi kontrolü, oyuncunun aynı oyunda başka aktif takımda bulunmama kontrolü, üyelik ekleme ve katılım isteği sonuçlandırma işlemleri atomik olarak yürütülür. Sistem, eşzamanlı istekler altında TOCTOU (*Time-of-Check to Time-of-Use*) yarış durumlarına düşmez ve BS-009 değişmezlerinin ihlal edilmesine hiçbir zaman izin vermez.

### Teams Modülü Rol–Yetki Özeti

| İşlem | İlgili FR | Misafir | Player | Kaptan | Admin |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Oyun kataloğunu görüntüleme | FR-001 | Evet | Evet | Evet | Evet |
| Oyun ekleme, düzenleme ve silme | FR-002, FR-003, FR-004 | Hayır | Hayır | Hayır | Evet |
| Takım arama ve listeleme | FR-006 | Evet | Evet | Evet | Evet |
| Takım kadrosu ve kadro geçmişini görüntüleme | FR-007 | Evet | Evet | Evet | Evet |
| Yeni takım oluşturma | FR-005 | Hayır | Evet | Evet | Evet |
| Bir takıma katılım isteği gönderme | FR-011 | Hayır | Evet | Evet | Evet |
| Kendi takımına gelen bekleyen katılım isteklerini görme | FR-012 | Hayır | Hayır | Evet | Hayır |
| Katılım isteğini kabul veya reddetme | FR-013 | Hayır | Hayır | Evet | Hayır |
| Takımdan üye çıkarma | FR-008 | Hayır | Hayır | Evet | Hayır |
| Kaptanlığı başka bir üyeye devretme | FR-009 | Hayır | Hayır | Evet | Hayır |
| Takımı dağıtma | FR-010 | Hayır | Hayır | Evet | Hayır |

> Notlar:
> - Kaptan yetkileri yalnızca kullanıcının kaptanı olduğu aktif takım için geçerlidir. `'admin'` ve `'organizer'` kullanıcıları `'player'` rolünü korudukları için Player işlemlerini de yapabilirler; ancak bir takımın kaptanı olmadıkları sürece o takımın kaptan işlemlerini gerçekleştiremezler.
> - `FR-014` (hesap devre dışı bırakma etkileri) Sistem tarafından [Users](users.md) (`FR-015`) akışı kapsamında otomatik olarak yürütülür.

---

## Takım İşlemleri

### Takım Oluşturma

- **FR-005 (Yeni Takım Kurma):** `'player'` rolüne sahip her aktif kullanıcı (teknik olarak her aktif kayıtlı kullanıcı), aşağıdaki ön koşullar sağlandığında bir oyun için yeni bir takım oluşturabilir:
  - **Ön Koşullar:**
    1. Seçilen oyun sistemde kayıtlı olmalıdır (BS-003).
    2. Kullanıcının seçilen oyunda halihazırda başka bir aktif takımı bulunmamalıdır (BS-009).
    3. Seçilen oyun içinde aynı ad veya kısaltmaya (tag) sahip başka bir aktif takım bulunmamalıdır (BS-005).
  - **Atomik Etkiler (BS-014):**
    1. Takım aktif olarak oluşturulur (BS-006).
    2. Takımı oluşturan kullanıcı takımın kaptanı atanır (BS-008) ve ilk aktif kadro üyeliği kaydedilir (BS-010).
    3. Kullanıcının **aynı oyundaki diğer takımlara** ait bekleyen tüm katılım istekleri sistem tarafından otomatik olarak geçersiz kılınarak **reddedildi** durumuna düşürülür.

### Takım Arama, Listeleme ve Kadro Görüntüleme

- **FR-006 (Takım Arama ve Listeleme):** Misafirler dahil herkes mevcut takımları listeleyebilir; takım adı, kısaltması (tag) ve bağlı olduğu oyuna göre arama ve filtreleme yapabilir. Sistem her takım için bağlı olduğu oyun, kaptan bilgisi, aktif/dağıtılmış durumu ve güncel kadro doluluğunu (mevcut aktif üye sayısı / oyunun takım büyüklüğü) sunar. Dağıtılmış takımlar, aynı ad veya kısaltmayla kurulmuş yeni aktif takımlarla karışmaması için durumlarıyla açıkça ayırt edilir.
- **FR-007 (Kadro ve Kadro Geçmişi Görüntüleme):** Misafirler dahil herkes bir takımın güncel kadrosunu (aktif üyeler ve mevcut kaptan) ve kadro değişikliği tarihçesini (hangi oyuncunun ne zaman katıldığı, ne zaman ve hangi nedenle ayrıldığı) kronolojik sırayla görüntüleyebilir (BS-010, BS-011).

### Kadro Yönetimi ve Kaptanlık Devri

- **FR-008 (Takımdan Oyuncu Çıkarma):** Yalnızca aktif bir takımın kaptanı, kendi dışındaki aktif bir üyeyi takımdan çıkarabilir; başka kullanıcıların istekleri yetkisiz olarak reddedilir.
  - **Kısıtlar:**
    1. Kaptan kendisini doğrudan kadrodan çıkaramaz; takımdan ayrılmak için önce kaptanlığı devretmeli (FR-009) veya takımı dağıtmalıdır (FR-010).
    2. Takımın, tamamlanmamış ve iptal edilmemiş bir turnuvada bekleyen veya onaylı bir kaydı bulunduğu sürece kadrodan oyuncu çıkarılamaz (kadro bütünlüğü korunur).
  - **Etkiler:** Çıkarılan oyuncunun aktif üyeliği ayrılma zamanı ve çıkarılma nedeni ile sonlandırılır; kayıt kadro geçmişinde saklanmaya devam eder (BS-010).

- **FR-009 (Kaptanlık Devri):** Yalnızca aktif bir takımın kaptanı, kaptanlığı aynı takımın aktif kadrosundaki başka bir aktif kullanıcıya devredebilir; başka kullanıcıların istekleri yetkisiz olarak reddedilir. Kaptanlık kendisine, pasif bir kullanıcıya veya takımın güncel aktif üyesi olmayan birine devredilemez (BS-008). Devir işlemi kadrodaki oyuncu sayısını değiştirmez.

### Takımın Dağıtılması (Disband)

- **FR-010 (Takımı Dağıtma):** Yalnızca aktif bir takımın kaptanı, takımını dağıtabilir; başka kullanıcıların istekleri yetkisiz olarak reddedilir.
  - **Ön Koşul:** Takımın herhangi bir tamamlanmamış ve iptal edilmemiş turnuvada bekleyen veya onaylı bir başvurusu (kaydı) bulunmamalıdır. Böyle bir kayıt varsa dağıtma işlemi reddedilir.
  - **Atomik Etkiler:**
    1. Takım durumu **dağıtılmış** olarak güncellenir ve dağıtılma zamanı kaydedilir (BS-006); takım fiziksel olarak silinmez (BS-007), geçmiş maçları ve sonuçları görünür kalır.
    2. Takımın adı ve kısaltması (tag), bağlı olduğu oyun için yeni aktif takımların kullanımına açılır (BS-005).
    3. Takımdaki tüm aktif kadro üyelikleri takımın dağıtılması nedeni ile sonlandırılır (BS-010).
    4. Takıma yapılmış tüm bekleyen katılım istekleri otomatik olarak **reddedildi** durumuna düşürülür.

### Katılım İsteği İşlemleri

- **FR-011 (Katılım İsteği Gönderme):** Oturum açmış aktif bir kullanıcı, aşağıdaki koşulların tamamı sağlandığında aktif bir takıma (isteğe bağlı başvuru mesajıyla) katılım isteği gönderebilir:
  1. Hedef takım aktif olmalı ve kadrosu dolu olmamalıdır (BS-006, BS-009).
  2. Başvuran oyuncu hedef takımın halihazırda aktif üyesi olmamalıdır (BS-011).
  3. Başvuran oyuncu, hedef takımın oynadığı oyunda başka bir aktif takımda yer almamalıdır (BS-009).
  4. Başvuran oyuncunun aynı takıma halihazırda **beklemede** durumunda başka bir katılım isteği bulunmamalıdır (BS-013).
  - Koşullar sağlandığında istek **beklemede** durumunda oluşturulur (BS-012).

- **FR-012 (Bekleyen Katılım İsteklerini Görüntüleme):** Yalnızca aktif bir takımın kaptanı, takımına gelmiş bekleyen katılım isteklerini listeleyebilir; başka kullanıcıların istekleri yetkisiz olarak reddedilir. Sistem her istek için başvuran oyuncu bilgilerini, başvuru mesajını, başvuru zamanını ve mevcut koşullar altında isteğin kabul edilebilirlik durumunu (takım kadrosunda boş yer bulunması ve başvuranın aynı oyunda başka bir aktif takımda olmaması) gösterir.

- **FR-013 (Katılım İsteğini Kabul veya Reddetme):** Yalnızca ilgili aktif takımın kaptanı, beklemedeki bir katılım isteğini karara bağlayabilir; başka kullanıcıların istekleri yetkisiz olarak reddedilir. Sistem, karar alma sürecinin tamamını atomik ve TOCTOU korumalı olarak yürütür (BS-014):
  - **Reddetme:** Kaptan isteği reddettiğinde istek **reddedildi** durumuna alınır; kararı veren kaptan ve karar zamanı kaydedilir (BS-012).
  - **Kabul Etme Girişimi:** Kaptan isteği kabul etmek istediğinde sistem karar anındaki güncel durumu atomik olarak değerlendirir ve sırasıyla aşağıdaki kuralları uygular:
    1. **Oyuncu zaten kaptanın takımının aktif üyesiyse:** Yeni bir kadro üyeliği oluşturulmaz; istek **kabul edildi** olarak sonuçlandırılır.
    2. **Oyuncu karar anında aynı oyunda başka bir aktif takımdaysa:** İstek kabul edilemez; sistem isteği otomatik olarak **reddedildi** durumuna düşürür.
    3. **Takım kadrosu doluysa:** İstek kabul edilemez; isteğin durumu değiştirilmez ve **beklemede** kalmaya devam eder (kadroda yer açıldığında yeniden değerlendirilebilir).
    4. **Tüm koşullar sağlanıyorsa:** İstek **kabul edildi** olarak işaretlenir, karar bilgileri kaydedilir, oyuncu takımın aktif kadrosuna eklenir (BS-010) ve oyuncunun **aynı oyundaki diğer takımlara** ait tüm bekleyen katılım istekleri sistem tarafından otomatik olarak geçersiz kılınarak **reddedildi** durumuna düşürülür.

### Hesap Devre Dışı Bırakma Etkileri

- **FR-014 (Hesap Devre Dışı Bırakıldığında Takım ve İstek Etkileri):** Bir kullanıcının hesabı Admin tarafından devre dışı bırakıldığında ([Users](users.md) `FR-015`), sistem aynı atomik işlem bütünlüğü içinde aşağıdaki etkileri yürütür:
  1. **Kaptan olunan aktif takımlar:**
     - Takımda kaptan dışında başka aktif üyeler varsa, kaptanlık **takıma en erken katılan aktif üyeye** devredilir (BS-008) ve devre dışı bırakılan kullanıcının üyeliği çıkarılma nedeni ile sonlandırılır (BS-010).
     - Kaptan takımdaki **tek aktif üye** ise (ve [Users](users.md) `FR-015` uyarınca takımın **Devam Ediyor** durumundaki bir turnuvada tamamlanmamış maçı yoksa) takım **dağıtılmış** durumuna alınır (BS-006, BS-007 — adı ve kısaltması aynı oyun için yeniden kullanıma açılır, BS-005), kullanıcının üyeliği takımın dağıtılması nedeni ile kapatılır (BS-010), bu takıma gönderilmiş tüm bekleyen katılım istekleri otomatik olarak **reddedildi** durumuna düşürülür (BS-012) ve takımın henüz başlamamış turnuvalardaki aktif kayıtları [Tournaments](tournaments.md) (`FR-012`) uyarınca geri çekilir.
  2. **Kaptan olunmayan aktif takımlar:** Kullanıcının diğer aktif takımlardaki üyelikleri çıkarılma nedeni ile sonlandırılır (BS-010).
  3. **Kullanıcının gönderdiği bekleyen katılım istekleri:** Kullanıcının başka takımlara göndermiş olduğu ve hâlâ **beklemede** olan tüm katılım istekleri sistem tarafından otomatik olarak **reddedildi** durumuna düşürülür (BS-012); pasif bir kullanıcının sonradan bir takıma kabul edilmesine izin verilmez.
  - **Modüller Arası Turnuva Etkisi Kuralı:** Çok üyeli bir takımdan bir üyenin hesap devre dışı bırakma nedeniyle ayrılmasıyla kadro sayısı oyun takım büyüklüğünün altına düşerse, takımın henüz **beklemede** olan turnuva başvuruları onay aşamasında tam kadro şartına takılır ([Tournaments](tournaments.md) `FR-008`); halihazırda **onaylı** olan turnuva kayıtları ise otomatik olarak iptal edilmez ve fikstür bütünlüğü korunur.
