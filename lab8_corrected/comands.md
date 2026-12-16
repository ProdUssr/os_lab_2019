```
docker compose up -d --wait fs
docker compose exec fs bash
```

```bash
cd /mnt/sqlitefs
mkdir docs
printf 'hello FUSE\n' > docs/test.txt
cat docs/test.txt
stat docs/test.txt
printf '!' >> docs/test.txt
ls -la docs
rmdir docs
sqlite3 /state/lab.db "SELECT id,parent_id,CAST(name AS TEXT),kind,size FROM nodes;"
sqlite3 /state/lab.db "SELECT file_id,chunk_index,hex(data) FROM file_data;"
: > docs/test.txt
stat docs/test.txt
rm docs/test.txt
rmdir docs
printf 'persistent\n' > saved.txt
cd /
exit
```

```
docker compose exec fs fusermount3 -u /mnt/sqlitefs
docker compose wait fs
docker compose up -d --wait fs
docker compose exec fs bash


cat /mnt/sqlitefs/saved.txt
sqlite3 /state/lab.db "PRAGMA integrity_check; PRAGMA foreign_key_check;"
exit


docker compose exec fs fusermount3 -u /mnt/sqlitefs
```


```
docker compose run --rm bench --full
```

```
docker compose cp s3_image.py fs:/lab/s3_image.py
 dd if=/lab/images.jpg of=/mnt/sqlitefs/images.jpg bs=1 status=progress
 
SELECT id, parent_id, CAST(name AS TEXT) AS anme, kind, size FROM nodes WHERE name = CAST('images.jpg' AS BLOB) AND parent_id=1;
SELECT chunk_index, typeof(data) AS type, length(data) AS bytes, hex(substr(data, 1, 16)) AS first_bytes FROM file_data WHERE file_id = (SELECT id FROM nodes WHERE name = CAST('images.jpg' AS BLOB) AND parent_id=1) ORDER BY chunk_index;
```


```
import boto3
from botocore.config import Config

s3 = boto3.client("s3", endpoint_url="http://minio:9000", aws_access_key_id="labadmin", aws_secret_access_key="lab-local-only-8291", region_name="us-east-1", config=Config(signature_version="s3v4", s3={"addressing_style": "path"}))

bucket = "lab-bucket"
if bucket not in [b["Name"] for b in s3.list_buckets()["Buckets"]]:
    s3.create_bucket(Bucket=bucket)

data = open("/lab/images.jpg", "rb").read()
print(len(data))
print(data[:32].hex())

response = s3.put_object(
    Bucket=bucket,
    Key="images.jpg",
    Body=data,
    ContentType="image/jpeg"
)

print(response)
```


```
docker compose up -d minio
docker compose up -d --wait fs
docker compose cp ../images.jpg fs:/lab/images.jpg

docker compose exec -T fs python - <<'PY'
import boto3
import hashlib
from botocore.config import Config

# Подключение к MinIO
settings = {
 "aws_access_key_id": "labadmin",
 "aws_secret_access_key": "lab-local-only-8291",
 "region_name": "us-east-1",
 "config": Config(
 signature_version="s3v4",
 s3={"addressing_style": "path"}
 )
}

s3 = boto3.client(
 "s3",
 endpoint_url="http://minio:9000",
 **settings
)

bucket = "lab-bucket"
key = "images.jpg"

# Создание бакета
if bucket not in [b["Name"] for b in s3.list_buckets()["Buckets"]]:
 s3.create_bucket(Bucket=bucket)

# Чтение изображения в бинарном виде
with open("/lab/images.jpg", "rb") as f:
 data = f.read()

# Загрузка через S3 API
response = s3.put_object(
 Bucket=bucket,
 Key=key,
 Body=data,
 ContentType="image/jpeg"
)

print("\n=== ЗАГРУЗКА ===")
print("HTTP:", response["ResponseMetadata"]["HTTPStatusCode"])

# Получение метаданных
meta = s3.head_object(Bucket=bucket, Key=key)

print("\n=== МЕТАДАННЫЕ ===")
print("Bucket:", bucket)
print("Key:", key)
print("Размер:", meta["ContentLength"], "байт")
print("Тип:", meta["ContentType"])
print("ETag:", meta["ETag"])

# Чтение первых 32 байтов
response = s3.get_object(
 Bucket=bucket,
 Key=key,
 Range="bytes=0-31"
)

print("\n=== БИНАРНЫЕ ДАННЫЕ ===")
print(response["Body"].read().hex(" "))

# Скачивание изображения обратно
restored = s3.get_object(
 Bucket=bucket,
 Key=key
)["Body"].read()

with open("/out/restored_minio.jpg", "wb") as f:
 f.write(restored)

# Проверка целостности
print("\n=== ПРОВЕРКА ЦЕЛОСТНОСТИ ===")
print("SHA256 оригинала:", hashlib.sha256(data).hexdigest())
print("SHA256 из MinIO: ", hashlib.sha256(restored).hexdigest())
print("Байты совпадают:", data == restored)

# Создание ссылки для просмотра в браузере
browser_s3 = boto3.client(
 "s3",
 endpoint_url="http://localhost:19000",
 **settings
)

url = browser_s3.generate_presigned_url(
 "get_object",
 Params={"Bucket": bucket, "Key": key},
 ExpiresIn=3600
)

print("\n=== ССЫЛКА НА ИЗОБРАЖЕНИЕ ===")
print(url)
PY
```