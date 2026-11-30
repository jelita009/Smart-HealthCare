import cv2
import time
import os
import asyncio
import threading
import webbrowser
import requests
import numpy as np
from collections import deque
from ultralytics import YOLO

try:
    import pyautogui
    pyautogui.FAILSAFE = False
    PYAUTOGUI_TERSEDIA = True
except ImportError:
    PYAUTOGUI_TERSEDIA = False

try:
    import edge_tts
    import pygame
    EDGE_TTS_TERSEDIA = True
except ImportError:
    EDGE_TTS_TERSEDIA = False

try:
    import pyttsx3
except ImportError:
    pyttsx3 = None

try:
    import speech_recognition as sr
except ImportError:
    sr = None

# ==========================================
# 1. KONFIGURASI SISTEM, WHATSAPP & TELEGRAM
# ==========================================
MODEL_PATH = "best.pt"
SUARA_AI_INDONESIA = "id-ID-GadisNeural"

# Nomor WhatsApp tujuan panggilan darurat (tanpa tanda +)
WA_NOMOR_DARURAT = "6289630790894"
IKON_TELPON_WA = "ikon_telpon_wa.png"

TELEGRAM_TOKEN = "9030493533:AAExADSuewvZd-ZRgrfm0GhYsr8P1PFsfaE"
TELEGRAM_CHAT_ID = "1899546014"

BATAS_WAKTU_TANYA = 7.0       # Wajib terjatuh 7 detik sebelum AI bertanya
TOLERANSI_HILANG_DETEKSI = 2.5 # Toleransi kedipan frame agar timer 15d tidak reset
WAKTU_PULIH_ANTI_SPAM = 4.0    # Harus normal 4 detik untuk reset pengunci anti-spam
CONFIDENCE_MIN = 0.35

KATA_KUNCI_AMAN = [
    "aman", "baik", "iya", "ya", "oke", "ok",
    "tidak apa", "gak papa", "nggak papa", "sadar", "halo"
]

LABEL_ID = {
    "falling": "Jatuh",
    "sitting": "Duduk",
    "walking": "Berjalan",
    "standing": "Berdiri"
}

WARNA_KELAS = {
    "falling": (68, 68, 239),    # Merah (BGR)
    "sitting": (246, 130, 59),   # Biru
    "walking": (22, 163, 74),    # Hijau
    "standing": (234, 179, 8)    # Kuning
}

status_ai = {
    "sedang_verifikasi": False,
    "selesai_kejadian": False,
    "judul_hud": "AI ASISTEN MEDIS | SIAGA",
    "sub_hud": "Sistem aktif memantau postur tubuh secara real-time.",
    "warna_hud": (22, 163, 74)
}

# ==========================================
# 2. FUNGSI SUARA AI NATURAL INDONESIA & STT
# ==========================================
async def _buat_audio_edge(teks, file_output):
    komunikasi = edge_tts.Communicate(teks, SUARA_AI_INDONESIA, rate="+5%")
    await komunikasi.save(file_output)

def bicara_ai(teks, file_output="suara_ai_temp.mp3"):
    print(f"[AI SUARA] {teks}")
    if EDGE_TTS_TERSEDIA:
        try:
            asyncio.run(_buat_audio_edge(teks, file_output))
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            pygame.mixer.music.load(file_output)
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                time.sleep(0.1)
            pygame.mixer.music.unload()
            return True
        except Exception as e:
            print(f"[EDGE-TTS WARNING] Beralih ke suara offline: {e}")

    if pyttsx3 is not None:
        try:
            try:
                import pythoncom
                pythoncom.CoInitialize()
            except Exception:
                pass
            engine = pyttsx3.init()
            engine.setProperty("rate", 160)
            engine.say(teks)
            engine.runAndWait()
            engine.stop()
        except Exception as e:
            print(f"[TTS ERROR] Gagal memutar suara AI: {e}")
    return False

def dengarkan_jawaban():
    if sr is None:
        print("[STT WARNING] Library SpeechRecognition belum terpasang.")
        return None
    recognizer = sr.Recognizer()
    try:
        with sr.Microphone() as source:
            recognizer.adjust_for_ambient_noise(source, duration=0.5)
            print("[MIC] Mendengarkan respons suara korban...")
            audio = recognizer.listen(source, timeout=6, phrase_time_limit=5)
        jawaban = recognizer.recognize_google(audio, language="id-ID").lower()
        print(f"[MIC TERDETEKSI] Korban berkata: '{jawaban}'")
        return jawaban
    except sr.WaitTimeoutError:
        print("[MIC] Tidak ada suara terdeteksi (Timeout).")
        return None
    except sr.UnknownValueError:
        print("[MIC] Suara tidak jelas / tidak dikenali.")
        return None
    except Exception as e:
        print(f"[MIC ERROR] Gagal mengakses mikrofon: {e}")
        return None

# ==========================================
# 3. FUNGSI PANGGILAN WHATSAPP & NOTIF TELEGRAM
# ==========================================
def panggil_whatsapp_otomatis(nomor_tujuan=WA_NOMOR_DARURAT):
    if not PYAUTOGUI_TERSEDIA:
        print("[WHATSAPP ERROR] PyAutoGUI belum terpasang! Jalankan: pip install pyautogui")
        return False

    if not os.path.exists(IKON_TELPON_WA):
        print(f"[WHATSAPP ERROR] File '{IKON_TELPON_WA}' belum ada di folder proyek!")
        return False

    nomor_bersih = nomor_tujuan.replace("+", "").replace(" ", "").strip()
    uri_wa = f"whatsapp://send?phone={nomor_bersih}"

    try:
        print(f"[WHATSAPP] Membuka ruang obrolan +{nomor_bersih}...")
        if os.name == "nt":
            os.startfile(uri_wa)
        else:
            webbrowser.open(uri_wa)

        # Tunggu jendela WhatsApp Desktop terbuka dan memuat kontak
        time.sleep(3.5)

        posisi_ikon = pyautogui.locateCenterOnScreen(IKON_TELPON_WA, confidence=0.75)
        if posisi_ikon is not None:
            pyautogui.click(posisi_ikon)
            print(f"[WHATSAPP] Panggilan suara ke +{nomor_bersih} berhasil dimulai!")
            return True
        else:
            print("[WHATSAPP WARNING] Ikon telepon tidak ditemukan. Pastikan jendela WhatsApp tidak tertutup.")
            return False
    except Exception as e:
        print(f"[WHATSAPP ERROR] Gagal melakukan panggilan WhatsApp: {e}")
        return False

def kirim_foto_telegram(frame_copy, caption_pesan):
    nama_file = "bukti_darurat.jpg"
    cv2.imwrite(nama_file, frame_copy)

    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendPhoto"
    try:
        with open(nama_file, "rb") as foto:
            respon = requests.post(
                url,
                data={
                    "chat_id": TELEGRAM_CHAT_ID,
                    "caption": caption_pesan,
                    "parse_mode": "Markdown"
                },
                files={"photo": foto},
                timeout=15
            )
        if respon.status_code == 200:
            print("[TELEGRAM] Foto bukti dan pesan berhasil terkirim!")
        else:
            print(f"[TELEGRAM] Gagal kirim foto ({respon.status_code}): {respon.text}")
    except Exception as e:
        print(f"[TELEGRAM ERROR] Gagal terhubung ke API Telegram: {e}")

# ==========================================
# 4. ALUR ESKALASI SUARA & DARURAT (BACKGROUND)
# ==========================================
def proses_verifikasi_jatuh_async(frame_snapshot, prob_jatuh, mode_tes=False):
    waktu_str = time.strftime("%d-%m-%Y %H:%M:%S")

    if mode_tes:
        status_ai["judul_hud"] = "TES DARURAT | MENELEPON WHATSAPP"
        status_ai["sub_hud"] = f"Kirim foto Telegram & panggil WA +{WA_NOMOR_DARURAT}..."
        status_ai["warna_hud"] = (68, 68, 239)

        bicara_ai("Peringatan darurat! Tidak ada respons terdeteksi. Menghubungi kontak darurat melalui WhatsApp sekarang.")
        pesan_tes = (
            "🚨 *DARURAT MEDIS: TIDAK SADARKAN DIRI (TES)* 🚨\n\n"
            "Sistem mendeteksi seseorang *TERJATUH* dan *TIDAK MERESPONS* pertanyaan suara AI!\n"
            f"• Status: *Tidak Sadarkan Diri*\n"
            f"• Panggilan WhatsApp ke: *+{WA_NOMOR_DARURAT}*\n"
            f"• Tingkat Keyakinan AI: *{prob_jatuh:.1f}%*\n"
            f"• Waktu Kejadian: *{waktu_str}*"
        )
        kirim_foto_telegram(frame_snapshot, pesan_tes)
        panggil_whatsapp_otomatis(WA_NOMOR_DARURAT)

        status_ai["sedang_verifikasi"] = False
        status_ai["selesai_kejadian"] = True
        return

    # Tahap 1: AI Bertanya dengan Suara Indonesia Natural
    status_ai["judul_hud"] = "AI ASISTEN MEDIS | BERTANYA"
    status_ai["sub_hud"] = "Menanyakan kondisi korban lewat speaker..."
    status_ai["warna_hud"] = (56, 189, 248)
    bicara_ai("Peringatan! Sistem mendeteksi Anda terjatuh. Apakah Anda baik-baik saja? Katakan aman jika Anda sadar.")

    # Tahap 2: Dengarkan Jawaban Korban
    status_ai["judul_hud"] = "AI ASISTEN MEDIS | MENDENGARKAN"
    status_ai["sub_hud"] = "Silakan ucapkan 'Aman' atau 'Baik' jika sadar..."
    jawaban = dengarkan_jawaban()

    terkonfirmasi_aman = False
    if jawaban:
        for kata in KATA_KUNCI_AMAN:
            if kata in jawaban:
                terkonfirmasi_aman = True
                break

    # Tahap 3A: Ada jawaban aman -> Kirim 1x notif laporan aman ke Telegram, TIDAK menelepon
    if terkonfirmasi_aman:
        status_ai["judul_hud"] = "KONDISI AMAN | PANGGILAN DIBATALKAN"
        status_ai["sub_hud"] = f"Respons diterima: '{jawaban}'. Laporan dikirim ke Telegram."
        status_ai["warna_hud"] = (22, 163, 74)

        bicara_ai("Baik, syukurlah Anda aman. Panggilan darurat dibatalkan.")
        pesan_aman = (
            "ℹ️ *LAPORAN KONDISI AMAN*\n\n"
            "Sistem mendeteksi pengguna sempat terjatuh selama 15 detik, namun merespons suara dan dalam keadaan sadar.\n"
            f"• Respons Suara: *\"{jawaban}\"*\n"
            f"• Waktu Kejadian: *{waktu_str}*\n\n"
            "Panggilan darurat WhatsApp tidak dilakukan."
        )
        kirim_foto_telegram(frame_snapshot, pesan_aman)

    # Tahap 3B: Tidak ada jawaban -> Kirim Foto Darurat Telegram + Telepon WhatsApp
    else:
        status_ai["judul_hud"] = "DARURAT! TIDAK SADARKAN DIRI"
        status_ai["sub_hud"] = f"Tidak ada respons! Menelepon WA +{WA_NOMOR_DARURAT}..."
        status_ai["warna_hud"] = (68, 68, 239)

        bicara_ai("Tidak ada respons terdeteksi. Menghubungi kontak darurat melalui panggilan WhatsApp sekarang.")
        pesan_darurat = (
            "🚨 *DARURAT MEDIS: TIDAK SADARKAN DIRI* 🚨\n\n"
            "Sistem mendeteksi seseorang *TERJATUH* dan *TIDAK MERESPONS* pertanyaan suara AI!\n"
            f"• Status Korban: *Tidak Sadarkan Diri*\n"
            f"• Panggilan WhatsApp ke: *+{WA_NOMOR_DARURAT}*\n"
            f"• Tingkat Keyakinan AI: *{prob_jatuh:.1f}%*\n"
            f"• Waktu Kejadian: *{waktu_str}*"
        )
        kirim_foto_telegram(frame_snapshot, pesan_darurat)
        panggil_whatsapp_otomatis(WA_NOMOR_DARURAT)

    status_ai["sedang_verifikasi"] = False
    status_ai["selesai_kejadian"] = True

# ==========================================
# 5. ANTARMUKA VISUAL (TOP HUD + SPLIT-SCREEN)
# ==========================================
def gambar_hud_atas(frame):
    overlay = frame.copy()
    cv2.rectangle(overlay, (16, 14), (624, 82), (24, 24, 27), -1)
    cv2.addWeighted(overlay, 0.78, frame, 0.22, 0, frame)
    cv2.rectangle(frame, (16, 14), (624, 82), status_ai["warna_hud"], 2)

    cv2.putText(frame, status_ai["judul_hud"], (28, 40),
                cv2.FONT_HERSHEY_SIMPLEX, 0.56, status_ai["warna_hud"], 2)
    cv2.putText(frame, status_ai["sub_hud"], (28, 66),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, (244, 244, 245), 1)

def buat_panel_bawah(lebar, tinggi, prob_ema, status_jatuh, sisa_waktu, fps):
    panel = np.full((tinggi, lebar, 3), (24, 24, 27), dtype=np.uint8)
    cv2.line(panel, (0, 0), (lebar, 0), (63, 63, 70), 2)

    cv2.putText(panel, "ANALISIS PROBABILITAS POSTUR (REAL-TIME)", (20, 30),
                cv2.FONT_HERSHEY_SIMPLEX, 0.58, (228, 228, 231), 2)
    cv2.putText(panel, f"FPS: {fps:.0f}", (lebar - 95, 30),
                cv2.FONT_HERSHEY_SIMPLEX, 0.48, (161, 161, 170), 1)

    urutan_kelas = ["falling", "sitting", "walking", "standing"]
    y_awal = 62
    for idx, kelas in enumerate(urutan_kelas):
        y = y_awal + (idx * 34)
        nilai = prob_ema.get(kelas, 0.0)
        persen = nilai * 100
        warna = WARNA_KELAS[kelas]

        cv2.putText(panel, LABEL_ID[kelas], (20, y + 14),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (244, 244, 245), 1)

        x_bar, lebar_bar, tinggi_bar = 120, 380, 16
        cv2.rectangle(panel, (x_bar, y), (x_bar + lebar_bar, y + tinggi_bar), (39, 39, 42), -1)
        panjang_isi = int(lebar_bar * min(max(nilai, 0.0), 1.0))
        if panjang_isi > 0:
            cv2.rectangle(panel, (x_bar, y), (x_bar + panjang_isi, y + tinggi_bar), warna, -1)

        cv2.putText(panel, f"{persen:5.1f}%", (x_bar + lebar_bar + 15, y + 14),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.52, (212, 212, 216), 1)

    y_status = 212
    if status_ai["sedang_verifikasi"]:
        teks_bawah = "ASISTEN AI AKTIF: Menunggu jawaban suara korban..."
        warna_teks = (56, 189, 248)
    elif status_ai["selesai_kejadian"]:
        teks_bawah = "TINDAKAN SELESAI (Anti-Spam Aktif | 'R' Reset)"
        warna_teks = (68, 68, 239)
    elif status_jatuh:
        teks_bawah = f"TERDETEKSI JATUH: AI bertanya dalam {sisa_waktu:.1f} detik..."
        warna_teks = (56, 189, 248)
    else:
        teks_bawah = "'V' Suara | 'W' Tes WA | 'T' Tes Darurat | 'R' Reset | 'Q' Keluar"
        warna_teks = (161, 161, 170)

    cv2.putText(panel, teks_bawah, (20, y_status),
                cv2.FONT_HERSHEY_SIMPLEX, 0.43, warna_teks, 1)

    return panel

# ==========================================
# 6. PROGRAM UTAMA
# ==========================================
def main():
    if not os.path.exists(MODEL_PATH):
        print(f"[ERROR] File '{MODEL_PATH}' tidak ditemukan!")
        return

    print("Memuat model YOLOv8 custom (best.pt)...")
    model = YOLO(MODEL_PATH)

    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        print("[ERROR] Kamera webcam tidak terdeteksi.")
        return

    print("[INFO] Sistem aktif. Pintasan: 'V' Suara, 'W' Tes WA, 'T' Tes Darurat, 'R' Reset, 'Q' Keluar.")
    prob_ema = {"falling": 0.0, "sitting": 0.0, "walking": 0.0, "standing": 0.0}
    alpha_ema = 0.35

    waktu_mulai_jatuh = None
    waktu_terakhir_jatuh = None
    waktu_mulai_pulih = None

    waktu_frame_sebelumnya = time.time()
    cx_halus = None
    riwayat_gerak = deque(maxlen=12)

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        sekarang = time.time()
        fps = 1.0 / max(sekarang - waktu_frame_sebelumnya, 1e-5)
        waktu_frame_sebelumnya = sekarang

        frame = cv2.flip(frame, 1)
        frame_tampil = cv2.resize(frame, (640, 480))

        hasil = model(frame_tampil, conf=CONFIDENCE_MIN, imgsz=320, verbose=False)[0]

        prob_saat_ini = {"falling": 0.0, "sitting": 0.0, "walking": 0.0, "standing": 0.0}
        box_terbaik = None
        conf_terbaik = 0.0

        for box in hasil.boxes:
            cls_id = int(box.cls[0])
            nama_kelas = model.names[cls_id].lower()
            conf = float(box.conf[0])

            if nama_kelas in prob_saat_ini:
                if conf > prob_saat_ini[nama_kelas]:
                    prob_saat_ini[nama_kelas] = conf

                if conf > conf_terbaik:
                    conf_terbaik = conf
                    box_terbaik = list(map(int, box.xyxy[0]))

        # Analisis geometri & perpindahan (Anti-Jitter)
        if box_terbaik is not None:
            x1, y1, x2, y2 = box_terbaik
            lebar_box = max(x2 - x1, 1)
            tinggi_box = max(y2 - y1, 1)
            rasio_wh = lebar_box / tinggi_box
            cx_mentah = (x1 + x2) / 2.0
            cy = (y1 + y2) / 2.0

            if cx_halus is None:
                cx_halus = cx_mentah
            else:
                cx_halus = (0.3 * cx_mentah) + (0.7 * cx_halus)

            riwayat_gerak.append((sekarang, cx_halus))

            if rasio_wh > 1.25 and cy > 230:
                prob_saat_ini["falling"] = max(prob_saat_ini["falling"], 0.85)
                prob_saat_ini["sitting"] *= 0.2
                prob_saat_ini["standing"] *= 0.2
            elif y2 > 455 and rasio_wh < 1.15 and prob_saat_ini["sitting"] >= 0.35:
                prob_saat_ini["sitting"] = max(prob_saat_ini["sitting"], 0.78)
                prob_saat_ini["walking"] = 0.0

            if len(riwayat_gerak) >= 8 and prob_saat_ini["falling"] < 0.40:
                t_awal, x_awal = riwayat_gerak[0]
                dt = max(sekarang - t_awal, 0.2)
                kecepatan_relatif = abs(cx_halus - x_awal) / (dt * max(lebar_box, 80))

                if kecepatan_relatif > 0.65 and rasio_wh < 1.05:
                    skor_jalan = min(0.90, 0.65 + (kecepatan_relatif * 0.20))
                    prob_saat_ini["walking"] = max(prob_saat_ini["walking"], skor_jalan)
                    prob_saat_ini["standing"] *= 0.35
        else:
            cx_halus = None
            riwayat_gerak.clear()

        for k in prob_ema:
            prob_ema[k] = (alpha_ema * prob_saat_ini[k]) + ((1 - alpha_ema) * prob_ema[k])

        kelas_dominan = max(prob_ema, key=prob_ema.get)
        skor_dominan = prob_ema[kelas_dominan]

        if box_terbaik is not None and skor_dominan > 0.25:
            x1, y1, x2, y2 = box_terbaik
            warna = WARNA_KELAS[kelas_dominan]
            label_teks = f"{LABEL_ID[kelas_dominan]} {skor_dominan*100:.0f}%"

            cv2.rectangle(frame_tampil, (x1, y1), (x2, y2), warna, 2)
            cv2.rectangle(frame_tampil, (x1, max(0, y1 - 24)), (x1 + len(label_teks) * 10, y1), warna, -1)
            cv2.putText(frame_tampil, label_teks, (x1 + 4, max(16, y1 - 7)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2)

        # ==========================================
        # LOGIKA TIMER 15 DETIK -> SUARA AI -> TELEGRAM + WA CALL
        # ==========================================
        sedang_jatuh = (kelas_dominan == "falling" and skor_dominan > 0.45)
        sisa_waktu = BATAS_WAKTU_TANYA

        if sedang_jatuh:
            waktu_terakhir_jatuh = sekarang
            waktu_mulai_pulih = None

            if waktu_mulai_jatuh is None:
                waktu_mulai_jatuh = sekarang

            durasi_jatuh = sekarang - waktu_mulai_jatuh
            sisa_waktu = max(0.0, BATAS_WAKTU_TANYA - durasi_jatuh)

            if not status_ai["sedang_verifikasi"] and not status_ai["selesai_kejadian"]:
                if sisa_waktu > 0:
                    status_ai["judul_hud"] = f"PERINGATAN JATUH | {sisa_waktu:.1f} DETIK"
                    status_ai["sub_hud"] = "AI akan menanyakan kondisi korban dalam hitungan mundur..."
                    status_ai["warna_hud"] = (56, 189, 248)
                else:
                    status_ai["sedang_verifikasi"] = True
                    t = threading.Thread(
                        target=proses_verifikasi_jatuh_async,
                        args=(frame_tampil.copy(), prob_ema["falling"] * 100, False),
                        daemon=True
                    )
                    t.start()
        else:
            if waktu_mulai_jatuh is not None:
                jeda_hilang = sekarang - (waktu_terakhir_jatuh or sekarang)
                if jeda_hilang <= TOLERANSI_HILANG_DETEKSI:
                    durasi_jatuh = sekarang - waktu_mulai_jatuh
                    sisa_waktu = max(0.0, BATAS_WAKTU_TANYA - durasi_jatuh)
                else:
                    waktu_mulai_jatuh = None
                    waktu_terakhir_jatuh = None
                    if not status_ai["sedang_verifikasi"] and not status_ai["selesai_kejadian"]:
                        status_ai["judul_hud"] = "AI ASISTEN MEDIS | SIAGA"
                        status_ai["sub_hud"] = "Sistem aktif memantau postur tubuh secara real-time."
                        status_ai["warna_hud"] = (22, 163, 74)

            if status_ai["selesai_kejadian"] and not status_ai["sedang_verifikasi"] and waktu_mulai_jatuh is None:
                if waktu_mulai_pulih is None:
                    waktu_mulai_pulih = sekarang
                elif (sekarang - waktu_mulai_pulih) >= WAKTU_PULIH_ANTI_SPAM:
                    status_ai["selesai_kejadian"] = False
                    status_ai["judul_hud"] = "AI ASISTEN MEDIS | SIAGA"
                    status_ai["sub_hud"] = "Sistem aktif memantau postur tubuh secara real-time."
                    status_ai["warna_hud"] = (22, 163, 74)
                    waktu_mulai_pulih = None
                    print("[INFO] Korban pulih. Sistem kembali SIAGA.")

        gambar_hud_atas(frame_tampil)
        panel_bawah = buat_panel_bawah(
            640, 235, prob_ema,
            (waktu_mulai_jatuh is not None),
            sisa_waktu, fps
        )
        tampilan_gabungan = np.vstack((frame_tampil, panel_bawah))
        cv2.imshow("Smart Healthcare - Deteksi Jatuh & Aktivitas", tampilan_gabungan)

        tombol = cv2.waitKey(1) & 0xFF
        if tombol == ord('q'):
            break
        elif tombol == ord('v'):
            threading.Thread(
                target=bicara_ai,
                args=("Halo, sistem Smart Healthcare aktif. Apakah Anda baik-baik saja?",),
                daemon=True
            ).start()
        elif tombol == ord('w'):
            threading.Thread(
                target=panggil_whatsapp_otomatis,
                args=(WA_NOMOR_DARURAT,),
                daemon=True
            ).start()
        elif tombol == ord('t') and not status_ai["sedang_verifikasi"]:
            print("[INFO] Menjalankan tes darurat lengkap (Telegram + WhatsApp Call)...")
            status_ai["sedang_verifikasi"] = True
            t = threading.Thread(
                target=proses_verifikasi_jatuh_async,
                args=(frame_tampil.copy(), max(prob_ema["falling"] * 100, 95.0), True),
                daemon=True
            )
            t.start()
        elif tombol == ord('r'):
            waktu_mulai_jatuh = None
            waktu_terakhir_jatuh = None
            waktu_mulai_pulih = None
            status_ai["sedang_verifikasi"] = False
            status_ai["selesai_kejadian"] = False
            status_ai["judul_hud"] = "AI ASISTEN MEDIS | SIAGA"
            status_ai["sub_hud"] = "Sistem aktif memantau postur tubuh secara real-time."
            status_ai["warna_hud"] = (22, 163, 74)
            print("[INFO] Status sistem dan anti-spam di-reset.")

    cap.release()
    cv2.destroyAllWindows()

if __name__ == "__main__":
    main()