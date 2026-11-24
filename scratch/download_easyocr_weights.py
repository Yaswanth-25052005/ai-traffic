import os
import zipfile
import requests
from pathlib import Path

target_dir = Path("models/easyocr")
target_dir.mkdir(parents=True, exist_ok=True)

models = {
    "craft_mlt_25k.pth": "https://github.com/JaidedAI/EasyOCR/releases/download/pre-v1.1.6/craft_mlt_25k.zip",
    "english_g2.pth": "https://github.com/JaidedAI/EasyOCR/releases/download/v1.3/english_g2.zip"
}

headers = {"User-Agent": "Mozilla/5.0"}

for model_name, url in models.items():
    dest_path = target_dir / model_name
    if dest_path.exists() and dest_path.stat().st_size > 100000:
        print(f"{model_name} already exists ({dest_path.stat().st_size / (1024*1024):.2f} MB). Skipping download.")
        continue

    zip_path = target_dir / f"{model_name}.zip"
    print(f"Downloading {model_name} from {url}...")
    resp = requests.get(url, headers=headers, stream=True, timeout=60)
    resp.raise_for_status()
    with open(zip_path, "wb") as f:
        for chunk in resp.iter_content(chunk_size=8192):
            f.write(chunk)
    print(f"Saved zip ({zip_path.stat().st_size / (1024*1024):.2f} MB). Extracting...")

    with zipfile.ZipFile(zip_path, "r") as z:
        z.extractall(target_dir)
    print(f"Extracted {model_name}. Status: {dest_path.exists()}")
    if zip_path.exists():
        zip_path.unlink()

print("\nModels in target_dir:")
for f in target_dir.glob("*"):
    print(f"  {f.name}: {f.stat().st_size / (1024*1024):.2f} MB")
