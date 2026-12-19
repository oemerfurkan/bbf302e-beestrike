---
comment: Bu doküman Tournaments modülünü kapsar.
updated: 19.12.2026
checklist: []
changelog: ["5.12.2026: Dökümantasyon oluşturuldu.","16.12.2026: FR-005 iptal davranışı ve BS-010 karar izi netleştirildi; FR-012 otomatik kayıt geri çekme kapsamı yalnızca henüz başlamamış turnuvalarla (draft/registration_open/registration_closed) sınırlandırıldı.","19.12.2026: Aşama tablosuna tur seri formatı (Best of N) yönetimi eklendi; BS-005 durum geçmişi önceki durum kuralı ve FR-004 tamamlanma geçişi bütünlüğü netleştirildi."]
---
# Tournaments

Bu doküman, BeeStrike platformunun **Tournaments** modülü için tek kaynak niteliğinde sistem dokümantasyonudur. Modül kapsamında turnuvaların tanımı, yaşam döngüsü ve durum geçişleri, takım kayıtları, seri başı (seed) atamaları, kayıt özetleri ve turnuva arama/filtreleme işlemleri tanımlanır.

**Sistem** ve **Uygulama** kavramları ile terminoloji (*kullanıcı* ve *misafir* ayrımı, ana roller `'player'`, `'admin'`, `'organizer'` ve örtük **Kaptan** rolü) [Users](users.md) ve [Teams](teams.md) dokümanlarındaki tanımlarla aynıdır. Bu dokümanda doğrudan veritabanı şema tasarımı veya uygulama implementasyon ayrıntıları yer almaz.

Dokümandaki kurallar ve gereksinimler iki ayrı kod ailesiyle sınıflandırılır:

- **Business Specification (`BS-xxx`):** *"Bu nedir?"* ve *"Sistemde hangi kurallar her zaman geçerlidir?"* sorularını yanıtlar. İş alanından doğan kavramları, varlıkları, özellikleri, durum tanımlarını, ilişkileri ve yapısal değişmezleri (*invariants*) tanımlar.
- **Functional Requirement (`FR-xxx`):** *"Sistem neyi, kim için, hangi koşullarda ve nasıl yapar?"* sorusunu yanıtlar. Aktörlerin (misafir, kullanıcı, kaptan, organizatör) veya sistemin kendisinin tetiklediği işlemleri, ön koşulları, iş akışlarını ve ortaya çıkan etkileri tanımlar.

Bu dokümandaki `BS-xxx` ve `FR-xxx` kodları Tournaments modülüne özgüdür ve önceki taslak/teklif dokümanlarındaki ilgili maddelerin güncel ve tek kaynağıdır.

---

## Turnuvalar (Tournaments)

Turnuva, platformda desteklenen tek bir oyun için düzenlenen tek elemeli (*single-elimination*) amatör e-spor organizasyonudur.

### Turnuvanın Özellikleri ve Yapısal Kuralları

- **BS-001 (Turnuva Kavramı ve Özellikleri):** Her turnuva aşağıdaki temel özelliklere sahiptir:
  - **Turnuva Adı:** Zorunlu, en fazla 120 karakter uzunluğundadır.
  - **Açıklama:** Opsiyonel, en fazla 1000 karakter uzunluğunda bilgilendirme metnidir.
  - **Bağlı Olduğu Oyun:** Zorunlu, sistemde kayıtlı desteklenen bir oyundur (BS-002).
  - **Atanmış Organizatör:** Turnuvayı yönetmekle sorumlu aktif `'organizer'` kullanıcısıdır (BS-002).
  - **Başlangıç ve Bitiş Tarihleri:** Zorunludur; bitiş tarihi başlangıç tarihinden önce olamaz.
  - **Maksimum Takım Sayısı:** Zorunlu, en az **2** olan bir tam sayıdır. Turnuvaya onaylanabilecek en fazla takım kontenjanını belirler.
  - **Ödül Havuzu:** Zorunlu, varsayılan olarak **0** olan, negatif olamayan kesin parasal değerdir.
  - **Durum ve Oluşturulma Zamanı:** Turnuvanın yaşam döngüsündeki mevcut durumu (BS-003) ve oluşturulma zamanıdır.
- **BS-002 (Oyun ve Organizatör Bağlılığı):** Her turnuva her zaman sisteme kayıtlı tam olarak bir oyun için düzenlenir ve her zaman tam olarak bir atanmış organizatöre sahiptir. Turnuva oluşturulduğunda atanmış organizatör, turnuvayı oluşturan `'organizer'` rolüne sahip aktif kullanıcıdır. Atanmış organizatör sonradan yalnızca bir **Admin** tarafından başka bir aktif organizatöre devredilebilir (bkz. [Users](users.md)).
- **BS-003 (Turnuva Durumları ve Yaşam Döngüsü):** Her turnuva aşağıdaki 6 durumdan birinde bulunur:
  1. **Taslak (`'draft'`):** Yeni oluşturulan her turnuvanın başlangıç durumudur. Turnuva detayları yalnızca bu aşamada düzenlenebilir.
  2. **Kayıt Açık:** Uygun takımların kaptanları turnuvaya kayıt başvurusu gönderebilir.
  3. **Kayıt Kapalı:** Yeni takım kayıtları kapanmıştır; fikstür (bracket) oluşturulmasına ve seri başı düzenlemelerine hazırlanılır.
  4. **Devam Ediyor:** Fikstür oluşturulmuş ve turnuva maçları başlamıştır.
  5. **Tamamlandı:** Final maçının resmi sonucu kesinleşmiş, nihai sıralama ve ödül dağılımı tamamlanmıştır. **Nihai durumdur**; sonradan değiştirilemez veya iptal edilemez.
  6. **İptal Edildi:** Turnuva tamamlanmadan sonlandırılmıştır. **Nihai durumdur**; turnuva tarihsel kayıt olarak görünür kalır.
- **BS-004 (Turnuva Silme Yasağı ve Tarihsel Saklama):** Turnuvalar hiçbir koşulda fiziksel olarak silinmez. İptal edilmiş ve tamamlanmış olanlar dahil tüm turnuvalar sistemde tarihsel kayıt olarak korunur.
- **BS-005 (Durum Geçmişi Kaydı):** Sistem, turnuva ilk oluşturulduğunda ve durumu her değiştiğinde **yalnızca eklemeli (*append-only*)** bir durum geçmişi kaydı tutar. Her kayıt; eski durum (yalnızca ilk oluşturma kaydında boştur; sonraki her durum değişikliğinde turnuvanın geçiş öncesindeki gerçek mevcut durumunu taşımak zorundadır ve yeni durumdan farklıdır), yeni durum, değişikliği gerçekleştiren yetkili, değişiklik zamanı ve isteğe bağlı açıklama notu (en fazla 300 karakter, ör. iptal gerekçesi) bilgilerini taşır (ayrıntılar için bkz. [Stats](stats.md) `BS-005`).

### Turnuva Aşamaları ve Geçiş Kuralları

Turnuvanın yaşam döngüsündeki tüm aşama geçişleri (kayıt açma, kayıt kapama, turnuvayı başlatma, tamamlama ve iptal etme) **atanmış organizatör** tarafından manuel olarak tetiklenir; otomatik tarih bazlı durum geçişi bulunmaz. Geriye dönük geçişe izin verilmez.

| Aşama | İzin Verilen Başlıca İşlemler | İzin Verilen Sonraki Durumlar |
| :--- | :--- | :--- |
| **Taslak (`'draft'`)** | Turnuva bilgilerini düzenleme (FR-003), iptal etme (FR-005) | Kayıt Açık, İptal Edildi |
| **Kayıt Açık** | Takım kayıt başvurusu (FR-006), bekleyen kaydı geri çekme (FR-007), kayıt onay/red (FR-008), seri başı atama (FR-009), iptal etme (FR-005) | Kayıt Kapalı *(bekleyen kayıt kalmamış olması şartıyla)*, İptal Edildi |
| **Kayıt Kapalı** | Seri başı atama/düzenleme (FR-009), fikstür oluşturma ve yeniden oluşturma, tur seri formatı belirleme, maç planlama, iptal etme (FR-005) | Devam Ediyor *(≥ 2 onaylı takım ve güncel fikstür şartıyla)*, İptal Edildi |
| **Devam Ediyor** | Maç planlama/yeniden planlama, henüz kilitlenmemiş turların seri formatını değiştirme, resmi sonuç girişi, kaptan sonuç raporları, rapor onay/red, sonuç düzeltme, iptal etme (FR-005) *(Fikstür ve seri başı kilitlidir)* | Tamamlandı *(bkz. [Stats](stats.md) `FR-001`)*, İptal Edildi |
| **Tamamlandı** | Yalnızca salt okunur görüntüleme (nihai durum; sonuçlar dondurulur, iptal edilemez) | *Yok* |
| **İptal Edildi** | Yalnızca salt okunur görüntüleme (nihai durum; tarihsel kayıt olarak saklanır) | *Yok* |

---

## Turnuva Kayıtları (Registrations) ve Seri Başı (Seeding)

Turnuva kaydı, aktif bir takımın belirli bir turnuvaya katılmak üzere yaptığı başvuruyu, bu başvurunun onay durumunu ve fikstür yerleştirme önceliğini (seri başı) temsil eder.

- **BS-006 (Turnuva Kaydı ve Özellikleri):** Her turnuva kaydı aşağıdaki özelliklere sahiptir:
  - İlgili turnuva ve başvuran takım,
  - **Kayıt Durumu:** **beklemede**, **onaylı**, **reddedildi** veya **geri çekildi** (yeni oluşturulan her kayıt varsayılan olarak **beklemede** durumundadır),
  - **Seri Başı (Seed):** İsteğe bağlı yerleştirme önceliği numarası (BS-009),
  - **Başvuru Zamanı:** Kaydın sisteme iletildiği zaman bilgisi,
  - **Karar Bilgileri:** Organizatör tarafından onaylama veya reddetme kararı verildiğinde kaydedilen karar veren organizatör ve karar zamanı (BS-010).
- **BS-007 (Turnuva Başına Tek Kayıt):** Bir takım, aynı turnuvaya en fazla bir kayıt oluşturabilir.
- **BS-008 (Maksimum Kontenjan Değişmezi):** Bir turnuvada **onaylı** durumdaki takım sayısı, turnuvanın maksimum takım sayısını (BS-001) hiçbir koşulda aşamaz.
- **BS-009 (Seri Başı / Seed Tanımı ve Kuralları):**
  - **Tanım:** Seri başı (*seed*), tek elemeli fikstürde onaylı takımların yerleştirme önceliğini belirleyen pozitif tam sayıdır. Daha küçük sayı daha yüksek önceliği ifade eder (1. seri başı en üst sıradadır). Fikstür oluşturulurken onaylı takım sayısı 2'nin kuvveti değilse en üst seri başları ilk turda hükmen tur atlama (*bye*) hakkı elde eder; seri başı atanmamış takımlar ise seri başı atanmış takımların ardından rastgele sırayla yerleştirilir.
  - **Varsayılan Değer:** Yoktur (atanmamış / boş). Bir kayıt onaylandığında başlangıçta seri başı atanmamış olur.
  - **Geçerli Değerler ve Kısıtlar:** Seri başı yalnızca **onaylı** durumdaki kayıtlara atanabilir (bekleyen, reddedilen veya geri çekilen bir kaydın seri başı değeri olamaz). Değer **1 ile turnuvanın maksimum takım sayısı arasında** bir tam sayı olmalıdır ve aynı turnuva içinde iki farklı takım aynı seri başı değerini paylaşamaz.
- **BS-010 (Kayıt Kararı Denetim İzi):** Bir kayıt organizatör tarafından onaylandığında veya reddedildiğinde, kararı veren organizatör ve karar zamanı kayıt üzerinde saklanır. Turnuvanın organizatörü sonradan bir Admin tarafından başka bir organizatöre devredilebildiği için (BS-002), bu denetim izi kararı gerçekte kimin ve ne zaman verdiğini korur. Beklemedeki bir kaydın karar bilgisi boştur; kaptan tarafından yapılan geri çekme işleminde (`FR-007`) karar bilgisi doldurulmaz, sistem tarafından onaylı bir kaydın geri çekilmesinde (`FR-012`) ise mevcut organizatör karar izi korunur.
- **BS-011 (Eşzamanlılık ve TOCTOU Koruması):** Kayıt onaylama ve kontenjan kontrolü atomik olarak yürütülür. Eşzamanlı onay girişimleri altında sistem TOCTOU (*Time-of-Check to Time-of-Use*) yarış durumlarına düşmez ve BS-008 kontenjan sınırının aşılmasına hiçbir zaman izin vermez.

### Tournaments Modülü Rol–Yetki Özeti

| İşlem | İlgili FR | Misafir | Player | Kaptan | Organizatör | Admin |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Turnuvaları arama, filtreleme ve görüntüleme | FR-001 | Evet | Evet | Evet | Evet | Evet |
| Yeni turnuva oluşturma | FR-002 | Hayır | Hayır | Hayır | Evet | Hayır |
| Turnuva bilgilerini düzenleme (yalnızca Taslak) | FR-003 | Hayır | Hayır | Hayır | Evet* | Hayır |
| Turnuva durumunu ilerletme | FR-004 | Hayır | Hayır | Hayır | Evet* | Hayır |
| Turnuva iptal etme | FR-005 | Hayır | Hayır | Hayır | Evet* | Hayır |
| Takımı turnuvaya kaydetme | FR-006 | Hayır | Hayır | Evet | Hayır | Hayır |
| Bekleyen turnuva kaydını geri çekme | FR-007 | Hayır | Hayır | Evet | Hayır | Hayır |
| Takımının kayıt olabileceği açık turnuvaları görme | FR-011 | Hayır | Hayır | Evet | Hayır | Hayır |
| Kayıt başvurusunu onaylama veya reddetme | FR-008 | Hayır | Hayır | Hayır | Evet* | Hayır |
| Onaylı takımlara seri başı (seed) atama / düzenleme | FR-009 | Hayır | Hayır | Hayır | Evet* | Hayır |
| Kayıt listesini ve durum bazlı özet sayıları görme | FR-010 | Hayır | Hayır | Hayır | Evet* | Hayır |

> Notlar:
> - `Evet*` işaretli işlemler yalnızca **ilgili turnuvanın atanmış organizatörü** tarafından gerçekleştirilebilir; başka bir organizatörün veya atanmış organizatör olmayan bir Admin'in istekleri yetkisiz olarak reddedilir.
> - Admin'in turnuva üzerindeki yetkisi yalnızca [Users](users.md) modülünde tanımlanan **turnuva organizatörü devri** işlemidir.
> - `'organizer'` ve `'admin'` kullanıcıları aynı zamanda bir takımın kaptanı ise o takım adına Kaptan işlemlerini gerçekleştirebilirler.
> - `FR-012` (hesap devre dışı bırakma sonucu kayıtların geri çekilmesi) Sistem tarafından [Users](users.md) (`FR-015`) ve [Teams](teams.md) (`FR-014`) akışı kapsamında otomatik olarak yürütülür.

---

## Turnuva İşlemleri

### Herkese Açık Arama ve Görüntüleme

- **FR-001 (Turnuva Arama ve Filtreleme):** Misafirler dahil herkes sistemdeki tüm turnuvaları (iptal edilmiş ve tamamlanmış olanlar dahil) görüntüleyebilir; **oyuna**, **duruma** ve **tarihe** (tarih aralığına) göre arama ve filtreleme yapabilir.

### Turnuva Yönetimi (Organizatör)

- **FR-002 (Turnuva Oluşturma):** Yalnızca aktif `'organizer'` rolüne sahip bir kullanıcı yeni turnuva oluşturabilir; diğer rollerin istekleri yetkisiz olarak reddedilir. Sistem tüm alanların geçerliliğini (BS-001) ve seçilen oyunun sistemde kayıtlı olduğunu doğrular; tek bir atomik işlemde turnuvayı **Taslak** durumunda oluşturur (BS-003), oluşturan kullanıcıyı atanmış organizatör olarak kaydeder (BS-002) ve ilk durum geçmişi kaydını yazar (BS-005).

- **FR-003 (Turnuva Düzenleme):** Yalnızca turnuvanın **atanmış organizatörü**, turnuva **yalnızca Taslak (`'draft'`) durumundayken** turnuva bilgilerini (oyun, ad, açıklama, başlangıç ve bitiş tarihleri, maksimum takım sayısı, ödül havuzu) düzenleyebilir. Taslak dışındaki herhangi bir durumda (Kayıt Açık, Kayıt Kapalı, Devam Ediyor, Tamamlandı veya İptal Edildi) düzenleme reddedilir; atanmış organizatör olmayan kullanıcıların istekleri yetkisiz olarak reddedilir.

- **FR-004 (Turnuva Durum Geçişleri):** Yalnızca turnuvanın **atanmış organizatörü**, turnuvayı izin verilen yaşam döngüsü sırasına göre bir sonraki aşamaya geçirebilir (**Taslak → Kayıt Açık → Kayıt Kapalı → Devam Ediyor → Tamamlandı**):
  - **Taslak → Kayıt Açık:** Turnuvayı takım başvurularına açar.
  - **Kayıt Açık → Kayıt Kapalı:** Yeni takım başvurularını kapatır. Bu geçişin yapılabilmesi için turnuvada **beklemede** durumunda hiçbir kayıt başvurusu kalmamış olması zorunludur (tüm bekleyen başvurular önce onaylanmalı, reddedilmeli veya geri çekilmelidir).
  - **Kayıt Kapalı → Devam Ediyor:** Turnuvanın başlatılabilmesi için en az **2 onaylı takım** bulunması ve güncel onaylı takımlar ile güncel seri başlarını yansıtan fikstürün (*bracket*) oluşturulmuş olması zorunludur (2'den az onaylı takımla turnuva başlatılamaz; fikstür üretildikten sonra seri başı değiştirildiyse başlatmadan önce fikstür yeniden oluşturulmalıdır). Bu geçişle birlikte fikstür ve seri başı atamaları kilitlenir (bkz. [Matches](matches.md) `BS-006`).
  - **Devam Ediyor → Tamamlandı:** Bu geçişin ön koşulları ile derece ve ödül kayıtlarını içeren atomik etkileri [Stats](stats.md) dokümanındaki `FR-001` maddesinde belirtildiği gibidir. Derece ve ödül kayıtları hesaplanıp dondurulmadan turnuvanın doğrudan **Tamamlandı** durumuna geçirilmesine izin verilmez.
  - Her durum geçişi, geçiş öncesindeki gerçek durumu içeren karşılık gelen durum geçmişi kaydıyla (BS-005) birlikte tek bir atomik işlemde gerçekleştirilir. İzin verilmeyen, atlamalı veya geriye dönük geçişler (özellikle **Tamamlandı** veya **İptal Edildi** nihai durumlarından çıkış) reddedilir.

- **FR-005 (Turnuva İptal Etme):** Yalnızca turnuvanın **atanmış organizatörü**, turnuvayı **Tamamlandı** (veya zaten **İptal Edildi**) durumuna geçmediği sürece herhangi bir aşamada iptal edebilir. **Tamamlandı** durumundaki turnuvalar iptal edilemez ve tamamlanmış olarak kalır. İptal işlemi turnuvanın durumunu **İptal Edildi** olarak günceller, durum geçmişi kaydını (isteğe bağlı iptal nedeni ile) atomik olarak yazar (BS-005) ve turnuva kaydını sistemde tarihsel veri olarak korur (BS-004). İptal anında mevcut olan kayıt ve maç satırları tarihsel anlık görüntü (*snapshot*) olarak korunur; turnuva artık aktif olmadığı için katılımcı takımların kadro çıkarma ve takım dağıtma üzerindeki turnuva kilidi otomatik olarak kalkar.

### Kayıt ve Seri Başı İşlemleri

- **FR-006 (Turnuvaya Kayıt Başvurusu):** Yalnızca aktif bir takımın **kaptanı**, takımını bir turnuvaya kaydetmek üzere başvuru yapabilir; başka kullanıcıların istekleri yetkisiz olarak reddedilir. Sistem aşağıdaki koşulların tamamını doğrular:
  1. Turnuva **Kayıt Açık** durumunda olmalıdır (BS-003).
  2. Turnuva maksimum takım sayısına ulaşmamış olmalıdır (mevcut onaylı takım sayısı < maksimum takım sayısı, BS-008).
  3. Turnuvanın oyunu ile takımın oyunu aynı olmalıdır.
  4. Takım aktif durumda olmalı ve bağlı olduğu oyun için **tam kadroya** (güncel aktif üye sayısı = oyunun takım büyüklüğü) sahip olmalıdır.
  5. Takım bu turnuvaya daha önce kayıt oluşturmamış olmalıdır (BS-007).
  - Tüm koşullar sağlandığında kayıt **beklemede** durumunda sisteme kaydedilir (BS-006).

- **FR-007 (Bekleyen Kaydı Geri Çekme):** Yalnızca ilgili takımın **kaptanı**, takımının **beklemede** durumundaki kaydını — yani turnuva organizatörü henüz onaylamadan önce — geri çekebilir. Sistem kaydın durumunu **geri çekildi** olarak günceller. Organizatör tarafından onaylanmış veya reddedilmiş kayıtlar kaptan tarafından geri çekilemez.

- **FR-008 (Kaydı Onaylama veya Reddetme):** Yalnızca turnuvanın **atanmış organizatörü**, turnuva **Kayıt Açık** durumundayken **beklemede** durumundaki bir kayıt başvurusunu onaylayabilir veya reddedebilir; diğer kullanıcıların istekleri yetkisiz olarak reddedilir.
  - **Reddetme:** Sistem kaydı **reddedildi** durumuna alır; kararı veren organizatör ve karar zamanı denetim izi olarak kaydedilir (BS-010).
  - **Onaylama (Atomik ve TOCTOU Korumalı — BS-011):** Sistem, kabul öncesinde aşağıdaki koşulların tamamını atomik olarak yeniden doğrular:
    1. Turnuva **Kayıt Açık** durumundadır.
    2. Mevcut onaylı takım sayısı turnuvanın maksimum takım sayısının altındadır (BS-008).
    3. Takım hâlâ aktiftir, oyunu turnuvanın oyunuyla aynıdır ve oyun için tam kadroya sahiptir.
    - Koşullar sağlanıyorsa kayıt **onaylı** durumuna alınır; kararı veren organizatör ve karar zamanı kaydedilir (BS-010). Herhangi bir koşul ihlal edilirse onaylama reddedilir.

- **FR-009 (Seri Başı Atama ve Güncelleme):** Yalnızca turnuvanın **atanmış organizatörü**, turnuva başlamadan önce (**Kayıt Açık** veya **Kayıt Kapalı** durumunda) **onaylı** takımlara seri başı (*seed*) değeri atayabilir, mevcut seri başını değiştirebilir veya kaldırabilir. Sistem, değerin geçerli aralıkta (1 ile maksimum takım sayısı arasında) olduğunu ve turnuva içinde başka bir takıma atanmadığını doğrular (BS-009). **Kayıt Kapalı** aşamasında fikstür oluşturulduktan sonra seri başı değiştirilirse, turnuvayı başlatmadan önce fikstürün yeniden oluşturulması gerekir (FR-004). Turnuva başladıktan (**Devam Ediyor**), tamamlandıktan veya iptal edildikten sonra seri başı değiştirilemez.

- **FR-010 (Kayıt Listesi ve Durum Bazlı Özet Görüntüleme):** Yalnızca turnuvanın **atanmış organizatörü**, turnuvasına ait tüm kayıt listesini (takım bilgileri, kayıt durumu, seri başı değeri, başvuru ve karar zamanları) her kayıt durumu için (**beklemede**, **onaylı**, **reddedildi**, **geri çekildi**) ayrı toplam sayılar ve kalan boş kontenjan (`maksimum takım sayısı - onaylı takım sayısı`) bilgisiyle birlikte görüntüleyebilir.

- **FR-011 (Uygun Açık Turnuvaları Görüntüleme):** Aktif bir takımın **kaptanı**, kendi takımının kayıt şartlarını (aynı oyun, **Kayıt Açık** durumu, boş kontenjan, tam kadro ve daha önce kayıt olunmamış olması) sağladığı turnuvaları listeleyebilir.

### Hesap Devre Dışı Bırakma Etkileri

- **FR-012 (Tek Kişilik Takım Dağıtımında Kayıtların Geri Çekilmesi):** Bir kullanıcının hesabı Admin tarafından devre dışı bırakıldığında ([Users](users.md) `FR-015`) ve bunun sonucunda kaptanı olduğu tek kişilik takım otomatik olarak dağıtıldığında ([Teams](teams.md) `FR-014`), sistem aynı atomik işlem bütünlüğü içinde bu takımın **henüz başlamamış** turnuvalardaki (**Taslak**, **Kayıt Açık** veya **Kayıt Kapalı** durumundaki) tüm **beklemede** ve **onaylı** kayıtlarını otomatik olarak **geri çekildi** durumuna alır ve varsa seri başı (*seed*) atamasını temizler (BS-009). Bu durum, onaylı kaydın kaptan tarafından geri çekilememesi kuralının (`FR-007`) tek sistem istisnasıdır.
  - **Devam Eden Turnuva ve Fikstür Kuralı:** Takımın **Devam Ediyor** durumundaki bir turnuvada henüz tamamlanmamış maçı varsa, hesap devre dışı bırakma işlemi baştan engellenir ([Users](users.md) `FR-015`). Takım **Devam Ediyor** durumundaki turnuvadan zaten elenmişse (tamamlanmamış maçı kalmadıysa), tarihsel katılım bütünlüğünü ve nihai derece tutarlılığını korumak için **onaylı** kaydı `withdrawn` yapılmaz, olduğu gibi korunur. **Kayıt Kapalı** durumundaki bir turnuvada fikstür üretilmişken bu yolla bir takım çekilirse, turnuva başlatılmadan önce `FR-004` gereği fikstürün güncel onaylı takımlarla yeniden üretilmesi zorunludur.
