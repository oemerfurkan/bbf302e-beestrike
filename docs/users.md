---
comment: Bu doküman Users modülünü kapsar.
updated: 19.12.2026
checklist: []
changelog: ["5.12.2026: Dökümantasyon oluşturuldu.","16.12.2026: BS-006 gamertag büyük/küçük harf duyarlılığı netleştirildi; FR-015 hesap devre dışı bırakma ön koşullarına 'devam eden turnuvada tamamlanmamış maçı bulunan tek kişilik takım' engeli (4. madde) eklendi.","19.12.2026: Organizatör rol tanımına tur seri formatı (Best of N) yönetimi eklendi; FR-011 aktivite akışında maçların seri bazında tek karşılaşma olarak gösterildiği netleştirildi."]
---
# Users

Bu doküman, BeeStrike platformunun **Users** modülü için tek kaynak niteliğinde sistem dokümantasyonudur. Modül kapsamında kullanıcı kavramı, kullanıcı özellikleri, roller, yetkilendirme esasları, oturum ve şifre güvenliği ile kullanıcıların ve yöneticilerin gerçekleştirebileceği tüm işlemler tanımlanır.

**Sistem:** Veritabanı içeren, semantik olarak modellenmiş, makul düzeyde soyutlama barındıran; çalışan, bütüncül ve iyi tanımlanmış parçalar bütünüdür. İş modellerini ve gereksinimleri kapsar. Sistem veritabanıyla karıştırılmamalıdır; veritabanı Sistem'in bir parçasıdır ancak Sistem'in sorumluluğunu üstlenemez ve yerine geçemez.

**Uygulama:** BeeStrike kapsamında geliştirilen çalışan koddur. Bu doküman esasen Sistem ile ilgilidir; Uygulama ve veritabanı implementasyon ayrıntılarına zorunlu olmadıkça girilmez, ancak Uygulama Sistem içinde çalışan ayrılmaz bir parçadır.

Bu dokümanda doğrudan veritabanı şema tasarımı yapılmaz. Dokümandaki kurallar ve gereksinimler iki ayrı kod ailesiyle sınıflandırılır:

- **Business Specification (`BS-xxx`):** *"Bu nedir?"* ve *"Sistemde hangi kurallar her zaman geçerlidir?"* sorularını yanıtlar. İş alanından doğan kavramları, varlıkları, özellikleri, durum tanımlarını, ilişkileri ve yapısal ya da güvenliğe ilişkin değişmezleri (*invariants*) tanımlar.
- **Functional Requirement (`FR-xxx`):** *"Sistem neyi, kim için, hangi koşullarda ve nasıl yapar?"* sorusunu yanıtlar. Aktörlerin (misafir, kullanıcı, admin) veya sistemin kendisinin tetiklediği işlemleri, ön koşulları, iş akışlarını ve ortaya çıkan etkileri tanımlar.

Bu dokümandaki `BS-xxx` ve `FR-xxx` kodları Users modülünün güncel ve tek kaynağıdır; önceki taslak ve teklif dokümanlarındaki maddelerin yerini alır. Her bir madde Sistem düzeyinde garanti edilen asgari kuralı tanımlar; açıkça sınırlandırılmamış ince ayrıntılar (örneğin kullanıcı adında izin verilen kesin karakter kümesi) gerektiğinde sonradan detaylandırılabilir.

---

## Kullanıcı

BeeStrike'ta bir kullanıcı, platforma kayıtlı ve benzersiz kimlik bilgilerine sahip bireysel hesabı temsil eder.

Terminoloji kuralı:
- Kayıtlı kullanıcılara bundan böyle doğrudan **kullanıcı** denilecektir.
- Kayıt olmamış veya oturum açmamış ziyaretçiler **misafir** olarak adlandırılacaktır.
- Bazı durumlarda *kullanıcı* ifadesi ikisini de kapsayabilir; böyle durumlarda ayrım öncesinde açıkça ifade edilecektir.

Sistemde kullanıcının **hesabı** ile herkese açık **oyuncu profili** kavramsal olarak ayrılır:

- **BS-001 (Kullanıcı Hesabı):** Her kayıtlı kullanıcının sistemde tam olarak bir kullanıcı hesabı bulunur.
- **BS-002 (Oyuncu Profili):** Her kullanıcının en fazla bir oyuncu profili olabilir. Oyuncu profili opsiyoneldir; kayıt sırasında oluşturulması zorunlu değildir.

---

## Kullanıcının Özellikleri

### Hesap Özellikleri
Bir kullanıcı hesabını sistemde tanımlayan temel özellikler kullanıcı adı, e-posta adresi ve hesap durumudur:

- **BS-003 (Kullanıcı Adı):** Her kullanıcı zorunlu olarak, 3–30 karakter uzunluğunda ve büyük/küçük harf duyarsız bir kullanıcı adına sahiptir. Sistem, kullanıcı adının her kullanıcı için benzersizliğini garanti eder.
- **BS-004 (E-posta Adresi):** Her kullanıcı zorunlu olarak, geçerli biçimde (en fazla 254 karakter) ve büyük/küçük harf duyarsız bir e-posta adresine sahiptir. Sistem, e-posta adresinin her kullanıcı için benzersizliğini garanti eder.
- **BS-005 (Aktif ve Pasif Kullanıcı):** Her kullanıcı hesabı iki durumdan birinde bulunur: **aktif** veya **pasif (devre dışı)**.
  - **Aktif kullanıcı:** Sisteme giriş yapabilen, oturum açabilen ve sahip olduğu roller kapsamında işlem gerçekleştirebilen kullanıcıdır. Yeni oluşturulan her hesap varsayılan olarak aktiftir.
  - **Pasif kullanıcı:** Sisteme giriş yapamayan, aktif oturumu bulunamayan ve yeni rol atanamayan; ancak geçmiş maçları, takım kadro tarihçesi, turnuva kayıtları ve istatistikleri sistemde korunan kullanıcıdır.
  - Sistem her hesabın oluşturulma zamanını ve yalnızca pasif hesapların devre dışı bırakılma zamanını tutar; aktif bir hesabın devre dışı bırakılma zamanı bulunmaz.

### Oyuncu Profili Özellikleri
Kullanıcının platformda diğer kullanıcılar ve misafirler tarafından görülebilen opsiyonel profil bilgileridir:

- **BS-006 (Oyuncu Takma Adı):** Oyuncu profili oluşturan her kullanıcı, en fazla 30 karakter uzunluğunda zorunlu bir oyuncu takma adına (gamertag) sahip olur. Sistem, kullanıcı adı ve e-posta adresinden (BS-003, BS-004) farklı olarak oyuncu takma adının tüm profiller arasında **büyük/küçük harf duyarlı** (case-sensitive) biçimde benzersizliğini garanti eder.
- **BS-007 (Opsiyonel Profil Özellikleri):** Oyuncu profili isteğe bağlı olarak 2 harfli standart ülke kodu (ISO 3166-1 alpha-2, ör. TR, US), bugünden önceki bir doğum tarihi ve en fazla 500 karakterlik biyografi bilgisi içerebilir. Sistem, profilin son güncellenme zamanını tutar.

---

## Kullanıcının Sistemdeki Rolleri

Roller kullanıcılara verilmiş yetki etiketleridir (tag). Bir kullanıcı bir veya birden fazla role sahiptir.

Şu anda sistemde 3 ana rol bulunmaktadır:
1. **Player (`'player'`):** Kayıtlı her kullanıcının sahip olduğu temel yarışmacı rolüdür. Profil yönetme, takım kurma veya takımlara katılım isteği gönderme ve kendi aktivitesini görüntüleme yetkisi verir.
2. **Admin (`'admin'`):** Platform yönetim rolüdür. Kullanıcı hesaplarını, rollerini ve oyun kataloğunu yönetme, turnuvaları başka organizatörlere devretme ve yönetim panelini görüntüleme yetkisi verir.
3. **Organizer (`'organizer'`):** Turnuva yönetim rolüdür. Kendi turnuvalarını oluşturma ve yönetme, takım kayıtlarını onaylama, seri başı (seed) atama, fikstür (bracket) oluşturma, tur seri formatı belirleme, maç planlama, sonuç girme/onaylama ve kontrol panelini görüntüleme yetkisi verir.

Ayrıca kaptanlık ve misafirlik gibi ana olmayan örtük (implicit) roller bulunmaktadır:
- **Captain (Kaptan):** Aktif bir takıma liderlik eden kullanıcıdır. Takım kadrosunu ve katılım isteklerini yönetme, kaptanlığı devretme, takımı dağıtma, takımı turnuvalara kaydetme ve maç sonucu raporlama yetkisine sahiptir.
- **Guest (Misafir):** Kayıtlı hesabı veya oturumu olmayan ziyaretçidir. Yalnızca kamuya açık alanları salt okunur olarak görüntüleyebilir ve yeni hesap kaydı oluşturabilir.

Rol sistemine ilişkin iş spesifikasyonları:

- **BS-008 (Varsayılan Player Rolü):** Her kullanıcı her zaman en az `'player'` rolüne sahiptir. Bir kullanıcıya `'organizer'` veya `'admin'` rolü verildiğinde `'player'` rolü ve yetkileri korunur.
- **BS-009 (Çoklu Rol, Tekillik ve Denetim):** Bir kullanıcı aynı anda birden fazla ana role sahip olabilir; ancak aynı rol bir kullanıcıya birden fazla kez atanamaz. Otomatik atanan `'player'` rolü dışındaki her rol ataması, rolü veren yetkili ve atama zamanı bilgilerini taşır.
- **BS-010 (Örtük Roller):** Kaptanlık ve misafirlik kalıcı rol ataması olarak tutulmaz. Kaptanlık, kullanıcının ilgili aktif takımın lideri olması bağlamından türetilir ve bir kullanıcı farklı oyunlarda birden fazla takımın kaptanı olabilir (her oyun için en fazla bir aktif takım kuralı geçerlidir). Misafir için sistemde hesap verisi saklanmaz.
- **BS-011 (Başlangıç Admini ve Süreklilik):** Sistem kurulumunda (başlangıç aşamasında) uygulamayı çalıştıran tarafından yapılandırılan en az bir aktif `'admin'` hesabı önceden tanımlı olarak yer alır. Bu başlangıç hesapları normal kayıt akışıyla değil, sistem kurulum/başlatma sürecinde oluşturulur; başlangıç adminlerinin `'admin'` ve `'organizer'` rolleri hiçbir yetkili tarafından geri alınamaz ve bu hesaplar devre dışı bırakılamaz. Ayrıca sistemin tüm yaşam döngüsü boyunca en az bir aktif `'admin'` hesabının bulunması zorunludur.

### Users Modülü Rol–Yetki Özeti

| İşlem | İlgili FR | Misafir | Player | Organizatör | Admin |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Kamuya açık sayfaları ve oyuncu profillerini görüntüleme | FR-001 | Evet | Evet | Evet | Evet |
| Yeni hesap kaydı | FR-006 | Evet | Hayır | Hayır | Hayır |
| Sisteme giriş | FR-007 | Evet | Hayır | Hayır | Hayır |
| Oturumdan çıkış | FR-008 | Hayır | Evet | Evet | Evet |
| Kendi aktif oturumlarını görüntüleme ve kapatma | FR-005 | Hayır | Evet | Evet | Evet |
| Şifre değiştirme | FR-009 | Hayır | Evet | Evet | Evet |
| Kendi oyuncu profilini oluşturma / düzenleme | FR-010 | Hayır | Evet | Evet | Evet |
| Kendi aktivitesini görüntüleme | FR-011 | Hayır | Evet | Evet | Evet |
| Rol verme / geri alma | FR-012, FR-013 | Hayır | Hayır | Hayır | Evet |
| Kullanıcı listeleme, arama ve engelli organizatörleri görme | FR-014 | Hayır | Hayır | Hayır | Evet |
| Hesap devre dışı bırakma / yeniden aktifleştirme | FR-015, FR-016 | Hayır | Hayır | Hayır | Evet |
| Turnuva organizatörü devretme | FR-017 | Hayır | Hayır | Hayır | Evet |

> Not: `'organizer'` ve `'admin'` kullanıcıları `'player'` rolünü korudukları için tüm Player işlemlerini de gerçekleştirebilirler (BS-008).

---

## Kullanıcı Yetkilendirme

Sistemde erişim kontrolü kimlik doğrulama (oturum) ve rol tabanlı yetkilendirme üzerine kuruludur:

- **FR-001 (Kamuya Açık ve Korumalı Erişim Kontrolü):** Sistem; oyun kataloğu, takımlar, turnuvalar, fikstürler, sıralamalar, istatistikler, turnuva geçmişi ve oyuncu profillerini misafirler dahil herkese salt okunur olarak sunar. Bunların dışındaki tüm alanlar ve işlemler için geçerli ve aktif bir oturum arar; kimliği doğrulanmamış erişimleri engeller (web arayüzünde giriş sayfasına yönlendirir).
- **FR-002 (Rol Bazlı Erişim Kontrolü):** Sistem, belirli bir rol gerektiren tüm yönetim alanlarında ve işlemlerde (ör. kullanıcı yönetimi, rol yönetimi, turnuva devri, oyun kataloğu) oturumu açık kullanıcının gerekli role sahip olduğunu doğrular. Oturumu açık ancak gerekli role sahip olmayan kullanıcıların isteklerini yetkisiz olarak reddeder.
- **FR-003 (Pasif Hesap Erişiminin Kesilmesi):** Sistem, oturum doğrulaması sırasında hesabın pasif (BS-005) duruma geçtiğini tespit ederse isteği reddeder ve açık kalmış ilgili oturumu hesabın devre dışı bırakılması nedeni ile derhal kapatır.

### Oturumlar

Oturum kavramına ilişkin iş spesifikasyonları:

- **BS-012 (Oturum Varlığı ve Çoklu Oturum):** Sistem, giriş yapan her aktif kullanıcı için sunucu tarafında bir oturum kaydı tutar. Bir aktif kullanıcı farklı cihaz veya istemcilerden aynı anda birden fazla aktif oturuma sahip olabilir.
- **BS-013 (Oturum Özellikleri):** Her oturum kaydı aşağıdaki özelliklere sahiptir:
  - Ait olduğu kullanıcı,
  - Başlangıç zamanı,
  - Son etkinlik zamanı (başlangıç zamanından önce olamaz),
  - Kapanış zamanı (oturum açıkken boştur; kapandığında başlangıç zamanından önce olamaz),
  - Kapanış nedeni (oturum açıkken boştur; kapandığında kapanış zamanı ile birlikte zorunludur — kullanıcı çıkışı, zaman aşımı, hesabın devre dışı bırakılması veya şifre değişikliği),
  - İsteğe bağlı istemci bilgileri (IP adresi ve istemci/tarayıcı tanımı).
- **BS-014 (Aktif Oturum Tanımı ve Zaman Aşımı):** Bir oturumun **aktif** sayılabilmesi için kapatılmamış olması ve son etkinlik zamanının son **30 dakika** içinde bulunması gerekir. 30 dakika boyunca işlem yapılmayan oturum aktifliğini yitirir.
- **BS-015 (Oturum Erişim Bilgisi Güvenliği):** Oturumu temsil eden gizli erişim anahtarı sistemde hiçbir zaman açık biçimde saklanmaz; yalnızca tek yönlü kriptografik özeti üzerinden doğrulanır.
- **BS-016 (Kapatılmış Oturumların Temizlenmesi):** Oturum kayıtları diğer iş varlıkları (maçlar, takımlar, turnuvalar, istatistikler) tarafından referans alınmadığından hesap silme yasağı (BS-019) kapsamına girmez. Sistem, kapatılmış oturumları belirlenen bir saklama süresi sonunda veya bakım politikası kapsamında kalıcı olarak temizleyebilir; ancak aktif bir oturum doğrudan silinemez, önce geçerli bir kapanış nedeni ile kapatılır.

Oturum yönetimine ilişkin fonksiyonel gereksinimler:

- **FR-004 (Oturum Etkinliği Güncelleme ve Zaman Aşımı Kapatma):** Sistem, kullanıcının doğrulanmış her isteğinde ilgili oturumun son etkinlik zamanını günceller. Son etkinliği üzerinden 30 dakika geçmiş (BS-014) bir oturumla erişim denendiğinde veya sistem bakımı sırasında süresi dolan oturumlar tespit edildiğinde, sistem bu oturumları zaman aşımı nedeni ile kapatır ve erişimi reddeder.
- **FR-005 (Aktif Oturumları Görüntüleme ve Kapatma):** Oturum açmış bir kullanıcı, hesabına ait yalnızca aktif durumdaki oturumları görüntüleyebilir ve aktif oturumunu kapatabilir. Kapanmış veya zaman aşımına uğramış geçmiş oturumlar aktif oturum listesinde gösterilmez.

### Şifreler ve Şifrelerin Saklanması

Kullanıcı şifreleri hesap güvenliğinin temel unsurudur ve kullanıcı hesabının görünür bir özelliği olarak değil, ayrı bir güvenlik mekanizması olarak ele alınır:

- **BS-017 (Şifrelerin Güvenli Saklanması):** Şifreler sistemin hiçbir katmanında düz metin olarak saklanmaz; kalıcı depolamada, hata mesajlarında veya sistem loglarında düz metin şifre yer alamaz. Şifreler yalnızca rastgele tuz (salt) içeren tek yönlü kriptografik özetleme yöntemiyle saklanır ve güvenli karşılaştırma yoluyla doğrulanır.
- **BS-018 (Asgari Şifre Uzunluğu):** Bir kullanıcı şifresi en az **8 karakter** uzunluğunda olmalıdır.

---

## Kullanıcı İşlemleri

### Kullanıcı Hesabı (Account)

Bir kullanıcı hesabı oluşturulduğu andan itibaren sistem boyunca kalıcı bir kimlik olarak varlığını sürdürür; aktif ve pasif durumları arasında geçiş yapabilir (BS-005), ancak kalıcı olarak silinmez (BS-019).

### Kayıt

- **FR-006 (Yeni Hesap Kaydı):** Yalnızca **misafirler** sisteme yeni hesap kaydı oluşturabilir. Misafir; kurallara uygun ve benzersiz bir kullanıcı adı (BS-003), geçerli ve benzersiz bir e-posta adresi (BS-004) ve asgari uzunluğu sağlayan bir şifre (BS-018) sağlar. Sistem, tek bir atomik işlem bütünlüğü içinde hesabı aktif olarak oluşturur (BS-005), şifreyi güvenli biçimde saklar (BS-017) ve kullanıcıya otomatik olarak `'player'` rolünü atar (BS-008). Kullanıcı adı veya e-posta çakışması durumunda kayıt reddedilir. Kayıt sırasında oyuncu profili oluşturulması zorunlu değildir (BS-002).

### Kayıt Silme

- **BS-019 (Hesap Silme Yasağı):** BeeStrike sisteminde kullanıcı hesapları hiçbir koşulda fiziksel olarak silinmez. Geçmiş maç sonuçları, takım kadro tarihçesi, turnuva kayıtları, istatistikler ve denetim izleri (rol atayan yönetici, karar veren organizatör vb.) kullanıcı kimliğine bağlı olduğundan hesapların silinmesi veri bütünlüğünü bozar. Kullanıcıların kendi hesaplarını silme veya kendi kendilerini devre dışı bırakma hakkı bulunmaz; bir hesabın erişime kapatılması yalnızca bir Admin tarafından devre dışı bırakma işlemiyle (FR-015) gerçekleştirilir.

### Giriş

- **FR-007 (Sisteme Giriş):** Aktif bir hesaba sahip kullanıcı, **kullanıcı adı veya e-posta adresi** (büyük/küçük harf duyarsız) ve şifresiyle sisteme giriş yapabilir. Sistem, kimlik bilgilerinin doğruluğunu ve hesabın aktif olduğunu (BS-005) kontrol eder; hatalı kimlik bilgisi veya pasif hesap durumunda girişi reddeder. Başarılı doğrulamada kullanıcı için sunucu tarafında yeni bir aktif oturum açar (BS-012, BS-013).

#### Giriş ve Kayıt Ayrımı

- **Kayıt (FR-006):** Sistemde daha önce var olmayan yeni bir kullanıcı kimliği oluşturur ve varsayılan `'player'` rolünü atar. Yalnızca misafirlere yöneliktir ve kalıcı bir hesap üretir.
- **Giriş (FR-007):** Sistemde halihazırda mevcut ve aktif durumdaki bir kullanıcı hesabının kimliğini doğrular ve geçici bir erişim oturumu başlatır. Yeni bir hesap veya rol oluşturmaz.
- Kayıt olma ile oturum başlatma kavramsal olarak birbirinden ayrıdır; yeni bir hesabın oluşturulması tek başına otomatik oturum açma zorunluluğu getirmez.

### Çıkış Yapma

- **FR-008 (Oturumdan Çıkış):** Oturum açmış bir kullanıcı mevcut oturumundan çıkış yapabilir. Sistem ilgili oturumu kullanıcı çıkışı nedeni ile kapatır (BS-013) ve istemci tarafındaki erişim bilgisini geçersiz kılar. Kullanıcının başka cihaz veya istemcilerdeki aktif oturumları bu işlemden etkilenmez.

### Şifre Değişikliği

- **FR-009 (Şifre Değiştirme):** Oturum açmış aktif bir kullanıcı, mevcut şifresini doğru girerek hesap şifresini değiştirebilir. Sistem, mevcut şifreyi doğrular; yeni şifrenin en az 8 karakter olmasını (BS-018) ve mevcut şifreden farklı olmasını zorunlu kılar. Yeni şifre güvenli biçimde kaydedilir (BS-017) ve işlem tamamlandığında hesap güvenliği gereği kullanıcının hesabına ait **tüm aktif oturumlar** şifre değişikliği nedeni ile kapatılır. Kullanıcının devam edebilmesi için yeni şifresiyle yeniden giriş yapması gerekir.

### Oyuncu Profili Yönetimi

- **FR-010 (Profil Oluşturma ve Güncelleme):** Oturum açmış bir kullanıcı, henüz profili yoksa yeni bir oyuncu profili oluşturabilir veya mevcut profilini güncelleyebilir (BS-002). Sistem, oyuncu takma adının zorunluluğunu ve benzersizliğini (BS-006) ile opsiyonel alanların geçerliliğini (BS-007) doğrular ve profilin son güncellenme zamanını kaydeder. Oluşturulan profiller misafirler dahil herkese açıktır (FR-001).

### Aktivite Görüntüleme

- **FR-011 (Kişisel Aktivite Akışı):** Oturum açmış bir kullanıcı, platform üzerindeki kendi etkinliğini tarihe göre yeniden eskiye sıralı tek bir birleşik akışta görüntüleyebilir. Sistem bu akışta şu üç kaynağı birleştirerek sunar:
  - Kullanıcının mevcut ve geçmiş takım üyelikleri,
  - Üyesi olduğu takımların, **kullanıcının kadroda bulunduğu tarih aralığında** gerçekleştirdiği turnuva kayıtları,
  - Kullanıcının kadroda bulunduğu tarih aralığında takımının oynadığı maçlar (seri formatından bağımsız olarak her biri tek karşılaşma) ve sonuçları (hükmen tur atlama / bye maçları hariç).

### Rollerin Verilip Alınması

Rol verme ve geri alma işlemleri yalnızca aktif bir **Admin** tarafından gerçekleştirilebilir (FR-002):

- **FR-012 (Rol Verme):** Admin, aktif durumdaki bir kullanıcıya `'organizer'` veya `'admin'` rolü verebilir. Sistem, hedef kullanıcının aktif olduğunu (BS-005) ve ilgili role halihazırda sahip olmadığını (BS-009) doğrular; rolü veren yönetici ve zaman bilgisiyle atamayı kaydeder. Pasif bir kullanıcıya rol verilemez. Yeni rol verildiğinde kullanıcının `'player'` yetkileri korunur (BS-008).
- **FR-013 (Rol Geri Alma):** Admin, bir kullanıcının `'organizer'` veya `'admin'` rolünü geri alabilir; sistem ilgili rol atamasını kaldırır. Sistem şu koruma kurallarını zorunlu kılar:
  - Varsayılan `'player'` rolü hiçbir kullanıcıdan geri alınamaz (BS-008).
  - Kullanıcı, henüz **tamamlanmamış ve iptal edilmemiş** (Taslak, Kayıt Açık, Kayıt Kapalı veya Devam Ediyor durumundaki) herhangi bir turnuvanın atanmış organizatörü ise `'organizer'` rolü geri alınamaz; önce bu turnuvaların başka aktif organizatörlere devredilmesi gerekir (FR-017).
  - Sistemdeki **son aktif adminin** `'admin'` rolü geri alınamaz (BS-011).

### Admin İşlemleri

Adminler, rol yönetiminin (FR-012, FR-013) yanı sıra aşağıdaki kullanıcı yönetimi ve turnuva devri işlemlerini yürütür:

- **FR-014 (Kullanıcı Listeleme, Arama ve Engelli Organizatörler):** Admin; tüm kullanıcıları listeleyebilir, kullanıcı adı veya e-posta üzerinden arama yapabilir ve aktif/pasif durumuna göre filtreleyebilir. Sistem, her kullanıcı için temel hesap bilgilerinin yanında sahip olduğu rolleri, anlık aktif oturum sayısını (BS-014 dikkate alınarak) ve üyesi olduğu aktif takım sayısını özet olarak sunar. Ayrıca Admin, bitmemiş turnuvaları nedeniyle devre dışı bırakılamayan veya `'organizer'` rolü geri alınamayan organizatörleri, sorumluluklarındaki bitmemiş turnuva sayıları ve sistemdeki toplam aktif admin sayısıyla birlikte görüntüleyebilir.

- **FR-015 (Hesap Devre Dışı Bırakma):** Admin, aktif bir kullanıcı hesabını devre dışı bırakabilir. Sistem bu işlemi **atomik** olarak yürütür; ön koşullardan biri sağlanmazsa hiçbir değişiklik uygulanmaz.
  - **Ön Koşullar (Engeller):**
    1. Hedef kullanıcı halihazırda aktif olmalıdır (zaten pasif olan bir hesap tekrar devre dışı bırakılamaz).
    2. Hedef kullanıcı sistemdeki **son aktif admin** ise devre dışı bırakılamaz (BS-011).
    3. Hedef kullanıcı, tamamlanmamış ve iptal edilmemiş herhangi bir turnuvanın atanmış organizatörü ise devre dışı bırakılamaz; ilgili turnuvaların tamamı önce başka aktif organizatörlere devredilmelidir (FR-017).
    4. Hedef kullanıcı, **Devam Ediyor** (`ongoing`) durumundaki bir turnuvada henüz tamamlanmamış (beklemede veya planlanmış) maçı bulunan aktif bir takımın **tek aktif üyesi** ise devre dışı bırakılamaz; önce organizatör ilgili maçı sonuçlandırmalı veya turnuvayı iptal etmelidir (bkz. [Teams](teams.md) `FR-014`, [Tournaments](tournaments.md) `FR-012`).
  - **Atomik Etkiler:**
    1. Hesap pasif duruma geçirilir ve devre dışı bırakılma zamanı kaydedilir (BS-005).
    2. Kullanıcının tüm açık oturumları hesabın devre dışı bırakılması nedeni ile kapatılır (BS-013).
    3. **Diğer Modüllerin Gerektirdiği İşlemler:** Aynı atomik işlem bütünlüğü içinde; kullanıcının takım üyelikleri, kaptanlık devri, tek kişilik takım dağıtımı ve bekleyen katılım istekleri için [Teams](teams.md) (`FR-014`) kuralları, dağıtılan takımın aktif turnuva kayıtlarının geri çekilmesi için [Tournaments](tournaments.md) (`FR-012`) kuralları yürütülür.

- **FR-016 (Hesap Yeniden Aktifleştirme):** Admin, daha önce devre dışı bırakılmış bir hesabı yeniden aktif hale getirebilir (BS-005). Sistem yalnızca hesabın aktiflik durumunu açar; önceden kapatılmış oturumları, sonlandırılmış takım üyeliklerini, devredilmiş kaptanlıkları, dağıtılmış takımları ve geri çekilmiş turnuva kayıtlarını geri yüklemez. Kullanıcının devre dışı bırakılmadan önce sahip olduğu ve ayrıca geri alınmamış rolleri korunur.

- **FR-017 (Turnuva Organizatörü Devri):** Admin, bir turnuvanın atanmış organizatörünü başka bir organizatöre devredebilir. Sistem aşağıdaki koşulları zorunlu kılar:
  - Yalnızca **tamamlanmamış ve iptal edilmemiş** (Taslak, Kayıt Açık, Kayıt Kapalı veya Devam Ediyor durumundaki) turnuvalar devredilebilir. Tamamlanmış veya iptal edilmiş turnuvalar tarihsel kayıt olarak dondurulmuştur ve bunlara organizatör devri reddedilir.
  - Yeni organizatör olarak atanacak kullanıcı mutlaka **aktif** (BS-005) ve **`'organizer'`** rolüne sahip olmalıdır.

### Organizer İşlemleri

Organizatörlerin turnuva oluşturma, düzenleme, durum geçişlerini yönetme, kayıt onaylama/reddetme, seri başı (seed) atama, fikstür (bracket) üretme, tur seri formatı belirleme, maç planlama, sonuç girme/onaylama, turnuvayı tamamlama ve kontrol paneli görüntüleme işlemleri [Tournaments](tournaments.md), [Matches](matches.md) ve [Stats](stats.md) modüllerinin kapsamındadır.

**Users** modülü bağlamında `'organizer'` rolüne sahip kullanıcılar için geçerli kurallar şunlardır:
- `'organizer'` rolü verildiğinde kullanıcının `'player'` yetkileri eksiksiz korunur (BS-008).
- Sorumluluğunda tamamlanmamış ve iptal edilmemiş herhangi bir turnuva bulunan organizatörün hesabı devre dışı bırakılamaz (FR-015) ve `'organizer'` rolü geri alınamaz (FR-013).
- Bu turnuvaların tamamı tamamlandığında, iptal edildiğinde veya bir Admin tarafından başka aktif organizatörlere devredildiğinde (FR-017) söz konusu kısıtlama kalkar.
