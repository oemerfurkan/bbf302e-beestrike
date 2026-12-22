---
comment: Bu doküman Stats modülünü kapsar.
updated: 19.12.2026
checklist: []
changelog: ["5.12.2026: Dökümantasyon oluşturuldu.","16.12.2026: BS-008 oyuncu istatistiklerinde esas alınan maç zamanı (tamamlanma zamanı, yoksa planlanan zaman) açıkça tanımlandı.","19.12.2026: Seri formatı (Best of N) kapsamında BS-002, BS-007 ve FR-006 güncellendi; seri (maç) galibiyeti ile kazanılan harita/oyun skoru ayrımı netleştirildi."]
---
# Stats

Bu doküman, BeeStrike platformunun **Stats** modülü için tek kaynak niteliğinde sistem dokümantasyonudur. Modül kapsamında tamamlanan turnuvaların nihai derece ve ödül dağılımı, turnuva durum geçmişi zaman çizelgesi, turnuva geçmişi, oyun bazında takım sıralamaları, takım ve oyuncu istatistikleri, iki takım arası kafa kafaya (*head-to-head*) kayıtlar ve yönetim kontrol paneli (*dashboard*) tanımlanır.

**Sistem** ve **Uygulama** kavramları ile terminoloji (*kullanıcı* ve *misafir* ayrımı, ana roller `'player'`, `'admin'`, `'organizer'` ve örtük **Kaptan** rolü) [Users](users.md), [Teams](teams.md), [Tournaments](tournaments.md) ve [Matches](matches.md) dokümanlarındaki tanımlarla aynıdır. Bu dokümanda doğrudan veritabanı şema tasarımı veya uygulama implementasyon ayrıntıları yer almaz.

Dokümandaki kurallar ve gereksinimler iki ayrı kod ailesiyle sınıflandırılır:

- **Business Specification (`BS-xxx`):** *"Bu nedir?"* ve *"Sistemde hangi kurallar her zaman geçerlidir?"* sorularını yanıtlar. İş alanından doğan kavramları, varlıkları, özellikleri, durum tanımlarını, ilişkileri ve yapısal değişmezleri (*invariants*) tanımlar.
- **Functional Requirement (`FR-xxx`):** *"Sistem neyi, kim için, hangi koşullarda ve nasıl yapar?"* sorusunu yanıtlar. Aktörlerin (misafir, kullanıcı, organizatör, admin) veya sistemin kendisinin tetiklediği işlemleri, ön koşulları, iş akışlarını ve ortaya çıkan etkileri tanımlar.

Bu dokümandaki `BS-xxx` ve `FR-xxx` kodları Stats modülüne özgüdür ve önceki taslak/teklif dokümanlarındaki ilgili maddelerin güncel ve tek kaynağıdır.

---

## Nihai Dereceler (Placements) ve Ödül Dağıtımı

Bir turnuva tamamlandığında, turnuvaya katılan her takımın eleme turuna göre elde ettiği nihai sıralama ve varsa kazandığı ödül kalıcı olarak kaydedilir.

- **BS-001 (Nihai Derece Kavramı ve Özellikleri):** Tamamlanan bir turnuvada yer alan her takım için sistemde tam olarak bir nihai derece kaydı bulunur. Her derece kaydı aşağıdaki özelliklere sahiptir:
  - **İlgili Turnuva ve Takım:** Her takım bir turnuvada en fazla bir derece kaydına sahip olabilir.
  - **Derece Aralığı (Başlangıç ve Bitiş Sırası):** En az 1 olan tam sayılardan oluşur ve bitiş sırası başlangıç sırasından küçük olamaz. Tekil sıralarda iki değer eşittir (ör. şampiyon için 1–1, ikinci için 2–2); aynı turda elenen takımların paylaştığı sıralarda ise aralığı ifade eder (ör. yarı finalde elenen iki takım için 3–4, bir önceki turda elenenler için 5–8).
  - **Elendiği Tur:** Takımın turnuvadan elendiği tur numarasıdır; şampiyon takım için boştur.
  - **Ödül Tutarı:** Negatif olamayan kesin parasal değerdir. Başlangıç sırası 3'ten büyük olan (ilk 3 dışındaki) dereceler için ödül tutarı her zaman **0** olmak zorundadır.
  - **Kayıt Zamanı:** Derece ve ödülün kesinleştirilip kaydedildiği zaman bilgisidir.
- **BS-002 (Eleme Turuna Göre Sıralama Kuralı):** Tek elemeli bir turnuva tamamlandığında takımların dereceleri elendikleri tura göre belirlenir:
  - Finalin kazananı **1.** (şampiyon),
  - Finalin kaybedeni **2.**,
  - Yarı finalde elenen takımlar **3. sırayı** paylaşır,
  - Daha erken turlarda elenen takımlar kendi elendikleri turun sıra aralığını (ör. 5.–8., 9.–16.) ödül almadan paylaşır.
  - Derece hesaplaması karşılaşmaların seri formatından (Bo1/Bo3/Bo5) bağımsızdır; yalnızca tamamlanmış gerçek maçların kazanan ve kaybeden taraflarına göre belirlenir.
- **BS-003 (Ödül Havuzu Dağıtım Kuralı):** Turnuvanın ödül havuzu, derecelendirilen takım sayısına göre aşağıdaki oranlarla bölüştürülür:
  - **3 veya daha fazla takımlı turnuva:** 1. sıraya **%50**, 2. sıraya **%30**, 3. sırayı paylaşan takımlara toplam **%20** (3. sırayı paylaşan takımlar arasında eşit bölünür). Daha alt sıralara ödül dağıtılmaz.
  - **2 takımlı turnuva:** 3. sıra bulunmadığından 1. sıraya **%70**, 2. sıraya **%30** dağıtılır.
  - Tüm ödül hesaplamaları kesin parasal aritmetikle yapılır. Yüzdelik hesaplamalarda veya 3. sırayı paylaşan takımlar arasında eşit bölünemeyen tutarlarda **aşağı yuvarlama** uygulanır (en küçük para birimi olan 2 ondalık basamağa); böylece aynı sırayı paylaşan takımlar her zaman eşit ödül alır ve dağıtılan toplam ödül hiçbir zaman turnuvanın ödül havuzunu aşmaz.
- **BS-004 (Derecelerin Dondurulması ve Silme Yasağı):** Derece ve ödül kayıtları, turnuva **Tamamlandı** durumuna geçirildiğinde **yalnızca bir kez** hesaplanıp kaydedilir. Turnuva tamamlandıktan sonra sonuçlar dondurulduğu için (bkz. [Matches](matches.md)) dereceler ve ödüller sonradan yeniden hesaplanmaz, değiştirilmez ve hiçbir koşulda fiziksel olarak silinmez.

---

## Turnuva Durum Geçmişi ve İstatistik İlkeleri

- **BS-005 (Turnuva Durum Geçmişi — Yalnızca Eklemeli Zaman Çizelgesi):** Bir turnuvanın oluşturulmasından nihai durumuna kadar geçirdiği her durum değişikliği kronolojik bir tarihçe kaydı olarak tutulur. Her kayıt aşağıdaki özellikleri taşır:
  - İlgili turnuva,
  - **Önceki Durum ve Yeni Durum:** İlk oluşturma kaydında önceki durum boştur; sonraki her kayıtta önceki durum ile yeni durum birbirinden farklı olmak zorundadır,
  - **Değişikliği Yapan Yetkili ve Değişiklik Zamanı,**
  - **Açıklama Notu:** İsteğe bağlı, en fazla 300 karakterlik açıklama metni (ör. iptal gerekçesi veya kapanış notu).
  - Durum geçmişi **yalnızca eklemelidir (*append-only*)**; geçmiş kayıtlar değiştirilmez ve silinmez.
- **BS-006 (Türetilmiş İstatistik İlkesi):** Takım sıralamaları, galibiyet/mağlubiyet sayıları, kazanma oranları, oyuncu istatistikleri, kafa kafaya (*head-to-head*) kayıtlar ve kontrol paneli (*dashboard*) özet sayıları kalıcı olarak saklanmaz. Tüm bu metrikler her zaman sistemdeki resmi tamamlanmış maçlardan, kadro üyeliklerinden, turnuva kayıtlarından ve nihai derecelerden anlık olarak türetilir.
- **BS-007 (İstatistiklerde Geçerli Maç Kuralı — Bye Hariç ve Seri İlkesi):** Tüm takım, oyuncu, sıralama ve kafa kafaya istatistik hesaplamalarında yalnızca **tamamlanmış** gerçek karşılaşmalar dikkate alınır. Hükmen tur atlama (*bye*), beklemedeki veya planlanmış maçlar istatistiklere dahil edilmez. Seri formatı (**Bo1**, **Bo3** veya **Bo5**) ne olursa olsun tamamlanmış her gerçek karşılaşma oynanan maç, galibiyet, mağlubiyet ve kazanma oranı hesaplamalarında **tek bir maç (seri)** olarak sayılır; bir seride kazanılan harita/oyun sayıları oynanan maç veya galibiyet sayısını çoğaltmaz (bkz. [Matches](matches.md) `BS-011`).
- **BS-008 (Oyuncu İstatistiklerinde Kadro Tarih Aralığı Kuralı):** Tamamlanmış bir gerçek maç, yalnızca oyuncunun **maçın gerçekleştiği zamanda** — öncelikle maçın tamamlanma zamanı, bu değer mevcut değilse planlanan zamanı esas alınarak — ilgili takımın aktif kadrosunda (katılım zamanı ile ayrılma zamanı dahil aralığında) bulunması halinde o oyuncunun istatistiklerine ve turnuva geçmişine sayılır.
- **BS-009 (Oyun Bazında Takım Sıralaması ve Eşitlik Kuralı):** Her oyun için takım sıralaması; önce **galibiyet sayısına** (büyükten küçüğe), eşitlik halinde **kazanma oranına** (büyükten küçüğe) göre belirlenir. Hem galibiyet sayısı hem kazanma oranı eşit olan takımlar **aynı sıra numarasını** paylaşır (*yoğun sıralama / dense rank*) ve kendi aralarında takım adına göre **alfabetik** olarak listelenir.

### Stats Modülü Rol–Yetki Özeti

| İşlem | İlgili FR | Misafir | Player | Kaptan | Organizatör | Admin |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Turnuvayı tamamlama, derece ve ödülleri kaydetme | FR-001 | Hayır | Hayır | Hayır | Evet* | Hayır |
| Turnuva geçmişi, nihai dereceler ve durum çizelgesini görme | FR-002 | Evet | Evet | Evet | Evet | Evet |
| Oyun bazında takım sıralamalarını görme | FR-003 | Evet | Evet | Evet | Evet | Evet |
| Takım istatistiklerini görme | FR-004 | Evet | Evet | Evet | Evet | Evet |
| Oyuncu istatistiklerini ve turnuva geçmişini görme | FR-005 | Evet | Evet | Evet | Evet | Evet |
| İki takım arası kafa kafaya (*head-to-head*) kayıtları görme | FR-006 | Evet | Evet | Evet | Evet | Evet |
| Kontrol panelini (*dashboard*) görüntüleme | FR-007 | Hayır | Hayır | Hayır | Evet | Evet |
| Genel platform özetini (ana sayfa sayaçları) görüntüleme | FR-008 | Evet | Evet | Evet | Evet | Evet |

> Not: `Evet*` işaretli işlem yalnızca **ilgili turnuvanın atanmış organizatörü** tarafından gerçekleştirilebilir; başka kullanıcıların istekleri yetkisiz olarak reddedilir.

---

## İstatistik, Sıralama ve Geçmiş İşlemleri

### Turnuva Kapanışı ve Derece Kaydı

- **FR-001 (Turnuvayı Tamamlama, Derece ve Ödülleri Kaydetme):** Yalnızca turnuvanın **atanmış organizatörü**, **Devam Ediyor** durumundaki bir turnuvayı sonlandırarak **Tamamlandı** durumuna geçirebilir (bkz. [Tournaments](tournaments.md) `FR-004`); başka kullanıcıların istekleri yetkisiz olarak reddedilir. Sistem aşağıdaki adımların tamamını tek bir **atomik** işlem bütünlüğünde yürütür (herhangi bir adım başarısız olursa hiçbir değişiklik kalıcı olmaz):
  1. Turnuvanın **Devam Ediyor** durumunda olduğunu ve *bye* dışındaki tüm maçların (final maçı dahil) resmi sonuca sahip (**tamamlandı**) olduğunu doğrular; eksik maç varsa işlemi reddeder.
  2. Eleme turlarına göre her takımın nihai derece aralığını (BS-002) ve ödül tutarını (BS-003) hesaplar.
  3. Turnuvanın durumunu **Tamamlandı** olarak günceller.
  4. Durum geçişini turnuva durum geçmişine (isteğe bağlı kapanış notuyla) ekler (BS-005).
  5. Hesaplanan tüm nihai derece ve ödül kayıtlarını dondurulmuş olarak kaydeder (BS-001, BS-004).

### Herkese Açık Geçmiş, Sıralama ve İstatistik Görüntüleme

- **FR-002 (Turnuva Geçmişi, Nihai Dereceler ve Durum Zaman Çizelgesi Görüntüleme):** Misafirler dahil herkes:
  - Geçmiş turnuvaların (tamamlanmış ve iptal edilmiş) listesini, tamamlanmış turnuvalar için şampiyon takım ve tamamlanma zamanı (durum geçmişinden) bilgileriyle birlikte görüntüleyebilir,
  - Tamamlanmış bir turnuvanın tüm nihai derece ve ödül tablosunu sıra önceliğine göre (aynı sırayı paylaşan takımlar alfabetik) inceleyebilir,
  - Herhangi bir turnuvanın oluşturulmasından son durumuna kadar tüm kronolojik durum geçmişini (BS-005) görüntüleyebilir.

- **FR-003 (Oyun Bazında Takım Sıralamalarını Görüntüleme):** Misafirler dahil herkes, seçilen bir oyun için takımların sıralama tablosunu (sıra numarası, takım adı ve kısaltması, oynanan maç sayısı, galibiyet sayısı, mağlubiyet sayısı ve kazanma oranı) BS-006, BS-007 ve BS-009 kurallarına göre görüntüleyebilir. Dağıtılmış takımlar tarihsel kayıtları korunduğu için sıralamada yer alabilir ve durumlarıyla açıkça ayırt edilir.

- **FR-004 (Takım İstatistiklerini Görüntüleme):** Misafirler dahil herkes, aktif veya dağıtılmış herhangi bir takımın genel istatistiklerini — oynanan maç sayısı, galibiyet sayısı, mağlubiyet sayısı, kazanma oranı, katıldığı turnuva sayısı ile elde ettiği dereceler ve kazandığı ödüller — görüntüleyebilir (BS-006, BS-007).

- **FR-005 (Oyuncu İstatistiklerini ve Turnuva Geçmişini Görüntüleme):** Misafirler dahil herkes, herhangi bir oyuncunun kariyer istatistiklerini (oynanan maç sayısı, galibiyet, mağlubiyet, kazanma oranı, katıldığı turnuva sayısı, en iyi derece ve şampiyonluk sayısı) ve turnuva bazlı geçmişini (katıldığı turnuvalar, oynadığı takım, o turnuvadaki maç/galibiyet/mağlubiyet sayıları ile takımın nihai derecesi ve ödülü) görüntüleyebilir (BS-006, BS-007, BS-008).

- **FR-006 (Kafa Kafaya — Head-to-Head — Kayıtları Görüntüleme):** Misafirler dahil herkes, seçilen iki farklı takım arasındaki kafa kafaya rekabet özetini (toplam oynanan gerçek maç/seri sayısı, her iki takımın birbirine karşı seri galibiyet sayıları ve toplam seri skoru — yani kazanılan toplam harita/oyun sayısı — karşılaştırması) ve iki takımın karşılaştığı tüm tamamlanmış maçların (turnuva adları, seri formatları, seri skorları ve tarihlerle) listesini görüntüleyebilir (BS-006, BS-007).

### Yönetim Kontrol Paneli (Dashboard)

- **FR-007 (Kontrol Panelini Görüntüleme):** Yalnızca aktif **`'admin'`** veya **`'organizer'`** rolüne sahip kullanıcılar platform kontrol panelini görüntüleyebilir; misafirlerin ve yalnızca `'player'` rolüne sahip kullanıcıların istekleri yetkisiz olarak reddedilir. Sistem bu panelde oyun bazında turnuva sayılarını (durumlara göre dağılımla birlikte) ve her oyundaki aktif takım sayılarını özet olarak sunar (BS-006).

### Genel Platform Özeti (Ana Sayfa)

- **FR-008 (Genel Platform Özetini Görüntüleme):** Misafirler dahil herkes, ana sayfada platform genelindeki yalnızca **toplu ve kişisel olmayan** sayaçları görüntüleyebilir: aktif oyuncu profili sayısı (aktif hesaplara ait), aktif takım sayısı, desteklenen oyun sayısı, kayıtları açık / devam eden / tamamlanmış turnuva sayıları, tamamlanmış (*bye* hariç) maç sayısı ve tamamlanmış turnuvalarda dondurulmuş derece kademelerinden dağıtılan toplam ödül tutarı. Bu özet hiçbir kullanıcıya ait kişisel veri içermez ve FR-007 kontrol panelinin yerine geçmez.
