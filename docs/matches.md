---
comment: Bu doküman Matches modülünü kapsar.
updated: 19.12.2026
checklist: []
changelog: ["5.12.2026: Dökümantasyon oluşturuldu.", "19.12.2026: Seri formatı (Best of N — Bo1/Bo3/Bo5) kuralları (BS-011), tur seri formatı değiştirme gereksinimi (FR-010) ve kenar durumları eklendi; skor/rapor doğrulama ve fikstür kilidi netleştirildi."]
---
# Matches

Bu doküman, BeeStrike platformunun **Matches** modülü için tek kaynak niteliğinde sistem dokümantasyonudur. Modül kapsamında tek elemeli fikstür (*bracket*) yapısı ve üretimi, tur bazlı seri formatı (*Best of N*) yönetimi, maç planlama, resmi sonuç girişi, kazananın otomatik ilerletilmesi, kaptan sonuç raporları, çelişkili rapor incelemesi ve sonuç düzeltme kuralları tanımlanır.

**Sistem** ve **Uygulama** kavramları ile terminoloji (*kullanıcı* ve *misafir* ayrımı, ana roller `'player'`, `'admin'`, `'organizer'` ve örtük **Kaptan** rolü) [Users](users.md), [Teams](teams.md) ve [Tournaments](tournaments.md) dokümanlarındaki tanımlarla aynıdır. Bu dokümanda doğrudan veritabanı şema tasarımı veya uygulama implementasyon ayrıntıları yer almaz.

Dokümandaki kurallar ve gereksinimler iki ayrı kod ailesiyle sınıflandırılır:

- **Business Specification (`BS-xxx`):** *"Bu nedir?"* ve *"Sistemde hangi kurallar her zaman geçerlidir?"* sorularını yanıtlar. İş alanından doğan kavramları, varlıkları, özellikleri, durum tanımlarını, ilişkileri ve yapısal değişmezleri (*invariants*) tanımlar.
- **Functional Requirement (`FR-xxx`):** *"Sistem neyi, kim için, hangi koşullarda ve nasıl yapar?"* sorusunu yanıtlar. Aktörlerin (misafir, kullanıcı, kaptan, organizatör) veya sistemin kendisinin tetiklediği işlemleri, ön koşulları, iş akışlarını ve ortaya çıkan etkileri tanımlar.

Bu dokümandaki `BS-xxx` ve `FR-xxx` kodları Matches modülüne özgüdür ve önceki taslak/teklif dokümanlarındaki ilgili maddelerin güncel ve tek kaynağıdır.

---

## Fikstür (Bracket) ve Maçlar (Matches)

Bir turnuvanın tüm karşılaşmaları, onaylanmış takımlar arasında oluşturulan tek elemeli (*single-elimination*) bir fikstür ağacı üzerinde yürütülür.

### Fikstür ve Maç Özellikleri

- **BS-001 (Tek Elemeli Fikstür Yapısı):** Bir turnuvanın fikstürü en az **2** onaylı takımdan oluşan tek elemeli bir eleme ağacıdır. Tur sayısı, onaylı takım sayısını kapsayan en küçük 2'nin kuvvetine göre belirlenir (1. tur ilk tur, en yüksek tur ise finaldir). Final dışındaki her maç, kazananın ilerleyeceği bir sonraki maça ve o maçtaki hedef tarafa (1. taraf veya 2. taraf) bağlıdır; bir sonraki maçın her bir tarafını en fazla bir önceki maç besleyebilir. Final maçının sonraki maç bağlantısı bulunmaz.
- **BS-002 (Maç Kavramı ve Özellikleri):** Her maç tam olarak bir turnuvaya aittir ve aşağıdaki temel özelliklere sahiptir:
  - **Fikstür Konumu:** Turnuva içinde benzersiz olan tur numarası (en az 1) ve o turdaki maç numarası (en az 1).
  - **Taraflar:** Karşılaşacak iki takım (1. taraf ve 2. taraf). Önceki turdaki besleyici maç sonuçlanana kadar ilgili taraf boş kalabilir; bir takım kendisiyle eşleşemez.
  - **Durum:** Her maç aşağıdaki 4 durumdan birinde bulunur (yeni oluşturulan normal maçlar varsayılan olarak **beklemede** durumundadır):
    1. **Beklemede:** Fikstürde oluşturulmuş ancak henüz oynanma zamanı planlanmamış ve resmi sonucu kaydedilmemiş maçtır. Önceki tur maçları tamamlanana kadar taraflardan biri veya ikisi boş olabilir.
    2. **Planlandı:** Oynanma tarih ve saati organizatör tarafından belirlenmiş, henüz resmi sonucu kaydedilmemiş maçtır. Planlanan zamanı geldiğinde veya geçtiğinde maç başlamış kabul edilir (BS-005).
    3. **Tamamlandı:** Organizatör tarafından doğrudan girilerek veya bir kaptan raporunun onaylanmasıyla resmi skoru ve kazananı kesinleşmiş maçtır (BS-003).
    4. **Hükmen Tur Atlama (*Bye*):** Onaylı takım sayısı 2'nin kuvveti olmadığında ilk turda yalnızca tek bir takımın yer aldığı, oynanmadan o takımın doğrudan kazanan sayılarak üst tura ilerlediği özel maçtır (BS-004).
  - **Seri Formatı (*Best of N*):** Karşılaşmanın kaç harita/oyun üzerinden oynanacağını belirleyen format (**Bo1**, **Bo3** veya **Bo5**; varsayılan olarak **Bo1**, bkz. BS-011).
  - **Planlanan Zaman:** Maçın oynanacağı isteğe bağlı tarih ve saat bilgisi.
  - **Resmi Sonuç Bilgileri:** İki tarafın seri skorları (kazanılan harita/oyun sayıları), kazanan takım, tamamlanma zamanı ve resmi sonucu kaydeden/onaylayan/düzelten organizatör bilgisi.
  - **İlerleme Bağlantısı:** Final dışındaki maçlar için kazananın yerleşeceği bir sonraki maç ve hedef taraf (1. veya 2. taraf).
- **BS-003 (Geçerli Resmi Sonuç, Seri Skoru ve Beraberlik Yasağı):** Tamamlanmış her maç geçerli bir resmi seri sonucuna sahip olmak zorundadır:
  - Her iki tarafın skoru, ilgili seride kazanılan harita/oyun sayısını ifade eden negatif olmayan bir tam sayıdır.
  - İki tarafın skoru birbirinden farklı olmalıdır (**beraberlik yasaktır**).
  - Kazanan takım mutlaka maçtaki iki takımdan biri olmalı ve skoru maçın seri formatı için gereken **galibiyet eşiğine** tam olarak eşit olmalıdır (Bo1'de **1**, Bo3'te **2**, Bo5'te **3**; bkz. BS-011).
  - Kaybeden takımın skoru **0** ile **(galibiyet eşiği − 1)** arasında olmalıdır (Bo1'de `0`, Bo3'te `0` veya `1`, Bo5'te `0`, `1` veya `2`). Kaybeden tarafın skoru galibiyet eşiğine ulaşamaz veya kazanan tarafın skorunu aşamaz.
- **BS-004 (Hükmen Tur Atlama — Bye):** Onaylı takım sayısı 2'nin kuvveti olmadığında eksik kalan ilk tur eşleşmeleri **hükmen tur atlama (bye)** maçı olarak temsil edilir. Bir *bye* maçında yalnızca tek bir takım bulunur ve bu takım maç oynamadan doğrudan kazanan sayılarak bir sonraki tura ilerler. *Bye* maçlarının skor bilgisi bulunmaz, tur seri formatı değişikliklerinden etkilenmez ve gerçek karşılaşma sayılmadığı için galibiyet, mağlubiyet ve kazanma oranı istatistiklerine dahil edilmez.
- **BS-005 (Maçın Başlamış Sayılması):** **Devam Ediyor** durumundaki bir turnuvaya ait bir maç, aşağıdaki iki koşuldan en az biri gerçekleştiğinde **başlamış** kabul edilir:
  1. Maçın resmi sonucu kaydedilmişse (**tamamlandı** durumu), **veya**
  2. Maç için belirlenmiş planlanan zaman geçmişse.
  - Bu tanım yalnızca turnuva başladıktan sonra geçerlidir ve resmi sonuç düzeltme sınırı (FR-009 — bir sonraki maçın henüz başlamamış olması şartı) için temel ölçüttür.
- **BS-006 (Maç Silme Politikası ve Fikstür Kilidi):** Bir turnuvadaki maçlar (ve bunlara bağlı sonuç raporları, zaman planlamaları ile tur seri formatı özelleştirmeleri) yalnızca **turnuva başlamadan önce** (**Kayıt Kapalı** aşamasında) fikstür yeniden oluşturulduğunda sistemden kaldırılır. Turnuva başladıktan (**Devam Ediyor** durumuna geçtikten) sonra fikstür kilitlenir ve maçlar hiçbir koşulda fiziksel olarak silinmez; turnuva geçmişi, dereceler ve istatistikler korunur.
- **BS-007 (Sonuçların Dondurulması):** Bir turnuva **Tamamlandı** (veya **İptal Edildi**) durumuna geçtikten sonra o turnuvadaki hiçbir maç planlanamaz, hiçbir turun seri formatı değiştirilemez, hiçbir yeni sonuç girilemez, rapor onaylanamaz ve mevcut resmi sonuçlar değiştirilemez.

---

## Sonuç Raporları (Result Reports)

Sonuç raporu, bir maçta karşılaşan takımların kaptanlarının maç skorunu ve kazananını organizatör onayına sunmasını sağlayan bildirim mekanizmasıdır.

- **BS-008 (Sonuç Raporu ve Özellikleri):** Her sonuç raporu aşağıdaki özelliklere sahiptir:
  - **İlgili Maç, Raporlayan Kaptan ve Raporlayan Takım:** Raporlayan takım, maçtaki iki takımdan biri; raporlayan kişi ise o takımın kaptanı olmak zorundadır.
  - **Bildirilen Sonuç:** Her iki taraf için negatif olmayan ve birbirinden farklı tam sayı seri skorları (**beraberlik yasaktır**) ile iddia edilen kazanan takım (maçtaki iki takımdan biri olup skorlar ilgili maçın güncel seri formatının geçerli skor kurallarına uymalıdır; bkz. BS-003, BS-011).
  - **Durum:** Her sonuç raporu aşağıdaki 4 durumdan birinde bulunur (yeni gönderilen raporlar varsayılan olarak **beklemede** durumundadır):
    1. **Beklemede:** Maçtaki takımlardan birinin kaptanı tarafından gönderilmiş, henüz organizatör tarafından karara bağlanmamış rapordur.
    2. **Onaylandı:** Organizatör tarafından kabul edilerek maçın resmi sonucuna dönüştürülmüş rapordur; bir maç için en fazla bir rapor bu durumda olabilir (BS-009).
    3. **Reddedildi:** Organizatör tarafından hatalı veya geçersiz bulunarak geri çevrilmiş rapordur; maçın resmi sonucunu değiştirmez.
    4. **Kapatıldı:** Maçın resmi sonucu başka bir raporun onaylanmasıyla, organizatörün doğrudan sonuç girmesiyle veya önceki tur sonucunun düzeltilmesiyle geçerliliğini yitirdiği için sistem tarafından otomatik olarak sonlandırılmış rapordur (BS-009).
  - **Zaman ve İnceleme Bilgileri:** Raporun gönderilme zamanı ile sonuçlandırıldığında inceleyen organizatör ve inceleme zamanı (rapor beklemedeyken inceleme zamanı boştur; sonuçlandığında inceleme zamanı zorunludur).
- **BS-009 (Rapor Tekilliği ve Otomatik Kapatılma):**
  - Bir maç için her takımın aynı anda en fazla **bir** bekleyen sonuç raporu bulunabilir.
  - Bir maç için en fazla **bir** onaylanmış sonuç raporu bulunabilir.
  - Bir maçın resmi sonucu kesinleştiğinde (bir raporun onaylanması veya organizatörün doğrudan sonuç girmesiyle), o maça ait diğer tüm bekleyen raporlar otomatik olarak **kapatıldı** durumuna alınır.
- **BS-010 (Atomiklik ve Eşzamanlılık Koruması):** Fikstür oluşturma/yeniden oluşturma, tur seri formatı değiştirme, doğrudan sonuç girme, rapor onaylama (kazananın bir sonraki maça ilerletilmesi ve bekleyen raporların kapatılması dahil) ile sonuç düzeltme (sonraki maçın güncellenmesi dahil) işlemlerinin her biri tek bir **atomik** işlem bütünlüğünde yürütülür. Herhangi bir adım başarısız olursa hiçbir kısmi değişiklik kalıcı olmaz; sistem eşzamanlı işlemler altında TOCTOU yarış durumlarına düşmez.
- **BS-011 (Seri Formatı — Best of N — ve Tur Tutarlılığı):**
  - **Desteklenen Formatlar ve Galibiyet Eşiği:** Sistem **Bo1** (1 harita/oyun, galibiyet eşiği **1**), **Bo3** (en fazla 3 harita/oyun, galibiyet eşiği **2**) ve **Bo5** (en fazla 5 harita/oyun, galibiyet eşiği **3**) seri formatlarını destekler; varsayılan seri formatı **Bo1**'dir.
  - **Tek Karşılaşma İlkesi:** Seri formatı ne olursa olsun her maç fikstürde ve istatistiklerde **tek bir karşılaşma** olarak ele alınır; üst tura ilerleme ve galibiyet/mağlubiyet sayıları harita sayısına göre değil karşılaşma (seri) sonucuna göre belirlenir (bkz. [Stats](stats.md) `BS-007`).
  - **Tur Bazlı Tutarlılık:** Aynı turnuvanın aynı turundaki tüm gerçek (*bye* dışındaki) maçlar, adil rekabet koşullarını korumak amacıyla her zaman aynı seri formatını taşır. Farklı turlar farklı seri formatlarına sahip olabilir (ör. çeyrek ve yarı finaller Bo3, final Bo5); ancak aynı tur içindeki gerçek maçlar farklı seri formatlarına bölünemez.
  - **Tur Formatı Kilidi:** Bir turdaki gerçek maçlardan herhangi biri **tamamlandı** durumuna geçtiğinde, (**Devam Ediyor** durumundaki turnuvada) **başlamış** kabul edildiğinde (BS-005) veya o maça ait **beklemede** durumunda bir kaptan sonuç raporu bulunduğunda, o turun seri formatı kilitlenir ve değiştirilemez.

### Matches Modülü Rol–Yetki Özeti

| İşlem | İlgili FR | Misafir | Player | Kaptan | Organizatör | Admin |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Fikstürü, yaklaşan maçları ve takım yolunu görüntüleme | FR-001 | Evet | Evet | Evet | Evet | Evet |
| Fikstür oluşturma ve yeniden oluşturma | FR-002 | Hayır | Hayır | Hayır | Evet* | Hayır |
| Maç planlama ve yeniden planlama | FR-003 | Hayır | Hayır | Hayır | Evet* | Hayır |
| Tur seri formatını (Bo1 / Bo3 / Bo5) değiştirme | FR-010 | Hayır | Hayır | Hayır | Evet* | Hayır |
| Doğrudan resmi maç sonucu girme | FR-004 | Hayır | Hayır | Hayır | Evet* | Hayır |
| Kaptan olarak maç sonucu raporu gönderme | FR-006 | Hayır | Hayır | Evet** | Hayır | Hayır |
| Bekleyen ve çelişkili sonuç raporlarını inceleme | FR-007 | Hayır | Hayır | Hayır | Evet* | Hayır |
| Sonuç raporunu onaylama veya reddetme | FR-008 | Hayır | Hayır | Hayır | Evet* | Hayır |
| Resmi maç sonucunu düzeltme | FR-009 | Hayır | Hayır | Hayır | Evet* | Hayır |

> Notlar:
> - `Evet*` işaretli işlemler yalnızca **ilgili turnuvanın atanmış organizatörü** tarafından gerçekleştirilebilir; başka organizatörlerin veya atanmış organizatör olmayan diğer kullanıcıların istekleri yetkisiz olarak reddedilir.
> - `Evet**` işaretli işlem yalnızca **ilgili maçta karşılaşan iki takımdan birinin kaptanı** tarafından gerçekleştirilebilir.
> - `FR-005` (kazananın otomatik ilerletilmesi) Sistem tarafından otomatik olarak yürütülür.

---

## Fikstür ve Maç İşlemleri

### Herkese Açık Fikstür ve Maç Görüntüleme

- **FR-001 (Fikstür, Yaklaşan Maçlar ve Takım Yolunu Görüntüleme):** Misafirler dahil herkes bir turnuvanın fikstürünü tur ve maç pozisyonu sırasına göre (taraflar, seri başı bilgileri, seri formatı, skorlar, kazanan, maç durumu ve planlanan zaman ile) görüntüleyebilir ve yaklaşan maçları takip edebilir. Ayrıca herkes, belirli bir takımın ilk tur karşılaşmasından finale doğru uzanan fikstür yolunu tur sırasıyla inceleyebilir.

### Fikstür Üretimi, Seri Formatı ve Maç Planlama (Organizatör)

- **FR-002 (Fikstür Oluşturma ve Yeniden Oluşturma):** Yalnızca turnuvanın **atanmış organizatörü**, kayıtlar kapandıktan sonra ve **turnuva başlamadan önce** (**Kayıt Kapalı** durumunda) onaylı takımlardan tek elemeli fikstürü oluşturabilir veya mevcut fikstürü yeniden oluşturabilir; başka kullanıcıların istekleri yetkisiz olarak reddedilir. Organizatör fikstür oluştururken tüm maçlar için geçerli başlangıç **seri formatını** (**Bo1**, **Bo3** veya **Bo5**; belirtilmezse varsayılan **Bo1**) seçebilir.
  - **Ön Koşullar:**
    1. Turnuva **Kayıt Kapalı** durumunda olmalıdır; turnuva başladıktan (**Devam Ediyor**), tamamlandıktan veya iptal edildikten sonra fikstür oluşturulamaz ve yeniden üretilemez (BS-006, BS-007).
    2. Turnuvada en az **2 onaylı takım** bulunmalıdır (BS-001).
    3. Başlangıç seri formatı belirtildiyse desteklenen değerlerden (**Bo1**, **Bo3** veya **Bo5**) biri olmalıdır (BS-011).
  - **Atomik Etkiler (BS-010):**
    1. Önceden oluşturulmuş bir fikstür varsa mevcut maçlar, bu maçlara yapılmış zaman planlamaları, tur seri formatı özelleştirmeleri ve bağlı sonuç raporları kaldırılır (BS-006).
    2. Onaylı takımlar seri başı önceliğine göre sıralanır; seri başı atanmamış takımlar seri başı atanmış takımların ardından **rastgele** sırayla yerleştirilir.
    3. Finalden ilk tura doğru tüm fikstür maçları seçilen başlangıç seri formatıyla ve sonraki maç bağlantılarıyla oluşturulur (BS-001, BS-011).
    4. Takım sayısı 2'nin kuvveti değilse en üst seri başları ilk turda **hükmen tur atlama (bye)** alır (BS-004) ve bu takımlar sistem tarafından otomatik olarak bir sonraki turdaki hedef taraflarına ilerletilir (FR-005).

- **FR-003 (Maç Planlama ve Yeniden Planlama):** Yalnızca turnuvanın **atanmış organizatörü**, fikstürü oluşturulmuş olup tamamlanmamış ve iptal edilmemiş (**Kayıt Kapalı** veya **Devam Ediyor**) bir turnuvadaki henüz tamamlanmamış ve *bye* olmayan bir maç için oynanma tarih ve saati belirleyebilir veya mevcut planı değiştirebilir; başka kullanıcıların istekleri yetkisiz olarak reddedilir. Planlanan zaman turnuvanın başlangıç ve bitiş tarihleriyle uyumlu olmalıdır. Planlama yapıldığında beklemedeki maç **planlandı** durumuna geçer.

- **FR-010 (Tur Seri Formatını Değiştirme):** Yalnızca turnuvanın **atanmış organizatörü**, bir turun seri formatını (**Bo1**, **Bo3** veya **Bo5**) değiştirebilir; başka kullanıcıların istekleri yetkisiz olarak reddedilir.
  - **Ön Koşullar:**
    1. Turnuva **Kayıt Kapalı** veya **Devam Ediyor** durumunda olmalıdır; **Taslak**, **Kayıt Açık**, **Tamamlandı** veya **İptal Edildi** durumundaki turnuvalarda format değiştirilemez (BS-007).
    2. Yeni seri formatı desteklenen değerlerden (**Bo1**, **Bo3** veya **Bo5**) biri olmalıdır (BS-011).
    3. İşlem belirli bir maç üzerinden tetikleniyorsa hedef maç **hükmen tur atlama (*bye*)** olmamalıdır (BS-004).
    4. İlgili turdaki gerçek (*bye* dışındaki) maçlardan **hiçbiri** tamamlanmış olmamalı, (**Devam Ediyor** durumundaki turnuvada) başlamış kabul edilmemeli (BS-005) ve bu maçların hiçbirine ait **beklemede** durumunda kaptan sonuç raporu bulunmamalıdır (BS-011).
    - *Not:* Önceki tur henüz sonuçlanmadığı için tarafları belirlenmemiş üst turların (ör. yarı final veya final) seri formatı, yukarıdaki ön koşullar sağlandığı sürece değiştirilebilir.
  - **Atomik Etkiler (BS-010):** Sistem, ilgili turdaki tüm gerçek (*bye* dışındaki) maçların seri formatını tek bir atomik işlemde yeni değere günceller; o turdaki *bye* maçlarına dokunulmaz. Tur zaten istenen formattaysa ve ön koşullar sağlanıyorsa işlem geçerli biçimde tamamlanır.

### Sonuç Girişi, Otomatik İlerleme ve Raporlama

- **FR-004 (Doğrudan Resmi Sonuç Girme):** Yalnızca turnuvanın **atanmış organizatörü**, **Devam Ediyor** durumundaki bir turnuvada her iki tarafı belli olan ve *bye* olmayan bir maçın resmi sonucunu doğrudan girebilir; başka kullanıcıların istekleri yetkisiz olarak reddedilir. Sistem skorların ve kazananın maçın seri formatına göre geçerliliğini doğrular (BS-003, BS-011) ve tek bir atomik işlemde (BS-010):
  1. Maçın skorlarını, kazananını, tamamlanma zamanını ve sonucu giren organizatörü kaydederek maçı **tamamlandı** durumuna alır,
  2. Kazanan takımı bir sonraki maça otomatik olarak ilerletir (FR-005),
  3. O maça ait tüm bekleyen kaptan raporlarını **kapatıldı** durumuna çeker (BS-009).

- **FR-005 (Kazananın Otomatik İlerletilmesi):** Bir maçın resmi sonucu kaydedildiğinde (FR-004 veya FR-008 ile) ya da ilk turda bir *bye* eşleşmesi oluşturulduğunda (FR-002), sistem final maçı olmaması kaydıyla kazanan takımı bağlı olduğu bir sonraki maçın ilgili tarafına (1. veya 2. taraf) otomatik olarak yerleştirir. Bu işlem, sonucu kaydeden veya fikstürü üreten işlemle aynı atomik bütünlükte yürütülür (BS-010).

- **FR-006 (Kaptanın Sonuç Raporu Göndermesi):** Yalnızca ilgili maçta karşılaşan **iki takımdan birinin kaptanı**, henüz resmi sonucu kaydedilmemiş bir maç için sonuç raporu gönderebilir; başka kullanıcıların istekleri yetkisiz olarak reddedilir.
  - **Ön Koşullar:**
    1. Turnuva **Devam Ediyor** durumunda olmalıdır (başlamamış, tamamlanmış veya iptal edilmiş turnuvalarda rapor gönderilemez, BS-007).
    2. Maçın her iki tarafı da belli olmalı, maç **beklemede** veya **planlandı** durumunda olmalı (*bye* veya **tamamlandı** olmamalı)dır.
    3. Raporlayan takımın bu maç için halihazırda **beklemede** durumunda başka bir raporu bulunmamalıdır (BS-009).
    4. Bildirilen seri skorları ve kazanan, maçın güncel seri formatı için geçerli olmalıdır (BS-003, BS-008, BS-011).
  - Koşullar sağlandığında rapor **beklemede** durumunda kaydedilir. Bir maçın resmi sonucu kesinleştikten sonra kaptanlar yeni rapor gönderemez; resmi sonuç yalnızca düzeltme işlemiyle (FR-009) değiştirilebilir.

- **FR-007 (Bekleyen ve Çelişkili Raporları İnceleme):** Yalnızca turnuvanın **atanmış organizatörü**, bir maça ait sonuç raporlarını ve resmi sonucu henüz kesinleşmemiş olup bekleyen kaptan raporu bulunan tüm maçları (ilgili maçın seri formatı dahil) inceleme kuyruğu olarak görüntüleyebilir. Sistem, aynı maç için iki takımın kaptanının farklı kazananlar bildirdiği **çelişkili raporları** açıkça işaretleyerek önceliklendirir.

- **FR-008 (Sonuç Raporunu Onaylama veya Reddetme):** Yalnızca turnuvanın **atanmış organizatörü**, **Devam Ediyor** durumundaki bir turnuvada henüz resmi sonucu bulunmayan bir maça ait **beklemede** durumundaki kaptan raporunu onaylayabilir veya reddedebilir; başka kullanıcıların istekleri yetkisiz olarak reddedilir.
  - **Onaylama (Atomik — BS-010):** Sistem rapordaki skorların maçın güncel seri formatı ile uyumlu olduğunu doğrular (BS-003, BS-011), raporu **onaylandı** olarak işaretler (inceleyen organizatör ve inceleme zamanı ile), rapordaki skorları ve kazananı maçın resmi sonucu olarak kaydederek maçı **tamamlandı** durumuna alır, kazananı bir sonraki maça otomatik ilerletir (FR-005) ve aynı maça ait diğer bekleyen raporları **kapatıldı** durumuna alır (BS-009).
  - **Reddetme:** Sistem raporu **reddedildi** olarak işaretler (inceleyen organizatör ve inceleme zamanı ile); maç resmi sonuçsuz kalmaya devam eder.

### Sonuç Düzeltme (Organizatör)

- **FR-009 (Resmi Sonuç Düzeltme):** Yalnızca turnuvanın **atanmış organizatörü**, **tamamlandı** durumundaki bir maçın resmi sonucunu düzeltebilir; başka kullanıcıların istekleri yetkisiz olarak reddedilir.
  - **Ön Koşullar:**
    1. Turnuva **Devam Ediyor** durumunda olmalıdır (tamamlanmış veya iptal edilmiş turnuvalarda sonuç değiştirilemez, BS-007).
    2. Maçın bağlı olduğu bir sonraki maç varsa, bu sonraki maç henüz **başlamamış** olmalıdır (BS-005). Sonraki maç başladıysa sonuç düzeltme reddedilir.
  - **Atomik Etkiler (BS-010):** Sistem yeni skorların ve kazananın maçın mevcut seri formatına göre geçerliliğini doğrular (BS-003, BS-011), maçın resmi sonucunu günceller (seri formatını değiştirmez) ve **kazanan takım değiştiyse** bir sonraki maçın ilgili tarafını yeni kazananla günceller; sonraki maça önceden düşmüş bekleyen bir rapor varsa geçersiz kılarak kapatır.
