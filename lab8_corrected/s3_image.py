import boto3
import hashlib
from botocore.config import Config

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

if bucket not in [b["Name"] for b in s3.list_buckets()["Buckets"]]:
 s3.create_bucket(Bucket=bucket)

with open("/lab/images.jpg", "rb") as f:
 data = f.read()

response = s3.put_object(
 Bucket=bucket,
 Key=key,
 Body=data,
 ContentType="image/jpeg"
)

print("HTTP:", response["ResponseMetadata"]["HTTPStatusCode"])

meta = s3.head_object(Bucket=bucket, Key=key)

print("\n=== МЕТАДАННЫЕ ===")
print("Bucket:", bucket)
print("Key:", key)
print("Размер:", meta["ContentLength"], "байт")
print("Тип:", meta["ContentType"])
print("ETag:", meta["ETag"])

response = s3.get_object(
 Bucket=bucket,
 Key=key,
 Range="bytes=0-31"
)

print(response["Body"].read().hex(" "))

restored = s3.get_object(
 Bucket=bucket,
 Key=key
)["Body"].read()

with open("/out/restored_minio.jpg", "wb") as f:
 f.write(restored)

print("SHA256 оригинала:", hashlib.sha256(data).hexdigest())
print("SHA256 из MinIO: ", hashlib.sha256(restored).hexdigest())
print("Байты совпадают:", data == restored)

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