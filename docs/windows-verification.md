# Windows kurulum doğrulaması

Temiz bir Windows makinesinde Dikte'yi kaynaktan kurup testlerin geçtiğini
doğrulama adımları. Ekipteki dört kişi de aynı adımları kendi makinesinde
uygular ve sondaki listeyi doldurur. Komutlar PowerShell içindir ve aksi
yazmadıkça deponun kök klasöründe çalıştırılır.

Son kullanıcı kurulumu için [README.windows.md](../README.windows.md) dosyasına
bakın.

## 1. Gerekenler

- Windows 10 veya 11
- Git: `winget install Git.Git`
- Python 3.11 veya üstü: `winget install Python.Python.3.12`
- ffmpeg, yalnızca mikrofondan kayıt için: `winget install Gyan.FFmpeg`.
  Testler ffmpeg istemez.

Kurulumdan sonra yeni bir PowerShell penceresi açın, PATH ancak o zaman
yenilenir. Sonra denetleyin:

```powershell
git --version
py -0p
```

`py -0p` kurulu Python sürümlerini yollarıyla listeler; en az bir satır 3.11
veya üstü olmalı.

## 2. Depoyu alma

```powershell
git clone https://github.com/H4ckTack/dikte.git
cd dikte
git status
```

Bir pull request'i doğruluyorsanız onun dalına geçin:

```powershell
git switch <dal-adı>
```

## 3. Sanal ortam

Temiz kurulum, önceki ortamdan hiçbir şey kalmaması demektir. Klasörde eski bir
`.venv` varsa önce onu silin ya da depoyu yeni bir klasöre klonlayın.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe --version
```

Başka bir sürüm kuruluysa `-3.12` yerine onu yazın (`-3.11`, `-3.13`). İkinci
komut 3.11 veya üstünü göstermeli.

Aşağıdaki komutlar ortamın Python'unu doğrudan çağırır, bu yüzden ortamı
etkinleştirmek gerekmez ve PowerShell'in betik çalıştırma ilkesi engel olmaz.
`.venv` klasörü `.gitignore` içindedir, commit'e girmez.

## 4. Bağımlılıklar

Tek bağımlılık PyQt6'dır, gerisi standart kütüphanedir.

```powershell
.\.venv\Scripts\python.exe -m pip install PyQt6
.\.venv\Scripts\python.exe -c "import PyQt6.QtWidgets, dikte.worker; print('ok')"
```

İkinci komut `ok` yazmalı.

## 5. Testler

Testler ağa, mikrofona veya gerçek ayarlarınıza dokunmaz.

Önce sessizlik teşhisi ve dikte zinciri:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_worker_vad_diagnostics tests.test_worker -v
```

Sonra tamamı; Windows'ta birkaç dakika sürebilir:

```powershell
.\.venv\Scripts\python.exe -m unittest discover
```

İkisi de `OK` ile bitmeli. Tam çalıştırmada `skipped` görmek normaldir: Linux
veya macOS'a özgü testler Windows'ta atlanır. `FAILED` veya `errors` normal
değildir.

## 6. Teşhis satırını elle görme (isteğe bağlı)

Bu adım ffmpeg ve bir mikrofon ister. Başka bir Dikte çalışıyorsa önce onu
kapatın, yoksa log bu pencereye düşmez.

```powershell
.\.venv\Scripts\python.exe -m dikte
```

Ayarlarda **Sessiz kayıtları atla** açıkken birkaç saniye hiç konuşmadan kayıt
yapın. Ekranda `Ses algılanmadı (… dB)` bildirimi, terminalde ise şuna benzeyen
tek bir satır görünmeli (sayılar mikrofona göre değişir):

```text
dikte: silence check rejected a recording: noise_db=-80.0 speech_db=-80.0 dynamic_db=0.0 voiced_seconds=0.00 reason=below_silence_floor
```

| `reason` | Anlamı |
| --- | --- |
| `below_silence_floor` | Kaydın gür kısmı bile mutlak eşiğin altında |
| `insufficient_voiced_duration` | Gürültü tabanının üstüne çıkan süre çok kısa |
| `flat_dynamics_near_floor` | Seviye eşiğe yakın ve neredeyse hiç değişmiyor: fan, uğultu |

`vad` modülü uyarlanmış eşiği bildiriyorsa satırda `effective_margin_db` de yer
alır. Satırda ses içeriği, dosya yolu veya API anahtarı bulunmaz.

## Sık karşılaşılan sorunlar

- **`py` bulunamadı:** Python kurulumunda "py launcher" seçilmemiş. Kurulumu
  onunla yineleyin ya da `py -3.12` yerine `python` yazın.
- **`python` Microsoft Store'u açıyor:** Ayarlar'da uygulama yürütme diğer
  adlarından `python.exe` girdisini kapatın.
- **`No module named 'PyQt6'`:** komut `.venv` dışındaki Python ile çalışmış.
  Başına `.\.venv\Scripts\python.exe` yazıldığından emin olun.
- **`No module named 'tests'`:** komut deponun kök klasöründe çalıştırılmamış.

## Ekip kontrol listesi

Her üye kendi sütununu, adımı kendi makinesinde tamamladıkça `x` ile doldurur.
Geçmeyen adımı boş bırakıp altına hatayı yazın.

| Adım | Üye 1 | Üye 2 | Üye 3 | Üye 4 |
| --- | :---: | :---: | :---: | :---: |
| Ad | | | | |
| Tarih | | | | |
| Windows sürümü | | | | |
| Python sürümü (3.11+) | | | | |
| Doğrulanan commit (`git rev-parse --short HEAD`) | | | | |
| Depo temiz klonlandı | | | | |
| `.venv` sıfırdan oluşturuldu | | | | |
| PyQt6 kuruldu, `ok` yazdı | | | | |
| Teşhis ve worker testleri `OK` | | | | |
| Tam test paketi `OK` | | | | |
| Teşhis satırı elle görüldü (isteğe bağlı) | | | | |

Notlar:
