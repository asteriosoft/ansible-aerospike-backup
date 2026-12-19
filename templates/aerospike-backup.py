#!/usr/bin/python3

import sys
import os
import shutil
import logging
import subprocess
import time
import requests
import boto3
from botocore.errorfactory import ClientError
from google.cloud import storage
from google import api_core

logging.basicConfig(format="%(asctime)s:%(levelname)s:%(message)s", level=logging.INFO)

backupDir = "{{ aerospike_backup_local_dir }}"
backupDiskThreshold = "{{ aerospike_backup_disk_space_threshold }}"
backupName = f"{time.strftime('%Y%m%d.%H%M')}.asb"
remoteStorage = "{{ aerospike_backup_remote_storage }}"
bucketName = "{{ aerospike_backup_bucket_name }}"
bucketDir = {{ 'f\"' + aerospike_backup_bucket_dir + '/{time.strftime(\'%Y\')}/{time.strftime(\'%m\')}\"' if aerospike_backup_bucket_dir_split_by_months else '\"' + aerospike_backup_bucket_dir + '\"' }}
useCompression = {{ aerospike_backup_use_compression }}
compressionLevel = {{ aerospike_backup_compression_level }}
deleteLocally = {{ aerospike_backup_delete_locally }}
skipWhenDelete = {{ aerospike_backup_skip_when_delete_locally }}
aerospikeHost = "{{ aerospike_backup_host }}"
aerospikePort = "{{ aerospike_backup_port}}"
aerospikeNamespaces = ['{{ aerospike_backup_namespaces | join("\', \'") }}']
aerospikeSets = "{{ aerospike_backup_sets }}"
aerospikeExcludeSets = [{{ aerospike_backup_exclude_sets | map('to_json') | join(', ') }}]
filePrefix = "{{ aerospike_backup_file_prefix }}"
telergamApiToken = "{{ aerospike_backup_telergam_api_token }}"
telegramChatId = "{{ aerospike_backup_telegram_chat_id }}"

if remoteStorage == "gcs":
    # Use GOOGLE_APPLICATION_CREDENTIALS env variable for GCP access
    gcs_client = storage.Client()

if remoteStorage == "s3":
    # Use AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY and AWS_DEFAULT_REGION env variables for AWS access
    s3_client = boto3.client('s3')

def send_to_telegram(api_token,chat_id,message):
    if ( api_token and chat_id ):
        api_url = f"https://api.telegram.org/bot{api_token}/sendMessage"
        try:
            requests.post(api_url, json={"chat_id": chat_id, "text": message})
        except Exception as error:
            logging.error(f"Failed send message to telegram with error: {error}")

def disk_space_check(path, threshold):
    total, used, free = shutil.disk_usage(path)
    percent = 100 * used / total
    if percent > float(threshold):
        logging.error(f"Backup disk is more than {percent} percent full. Skip backup creation")
        send_to_telegram(telergamApiToken, telegramChatId, "Aerospike-backup: Not enough disk space to create an aerospike backup")
        sys.exit(1)

def namespace_sets_except(host, port, namespace, exclude):
    # "ns=<ns>:set=<set>:objects=..." entries separated by ";"
    process = subprocess.run(['asinfo', '-h', host, '-p', port, '-v', f'sets/{namespace}'],
                             capture_output=True, text=True)
    sets = []
    for entry in process.stdout.strip().split(';'):
        fields = dict(f.split('=', 1) for f in entry.split(':') if '=' in f)
        if fields.get('set') and fields['set'] not in exclude and fields['set'] not in sets:
            sets.append(fields['set'])
    if process.returncode != 0 or not sets:
        logging.error(f"Can't read the sets of namespace {namespace} (asinfo return code {process.returncode})")
        send_to_telegram(telergamApiToken, telegramChatId, "Aerospike-backup: can't read the sets of the namespace, backup skipped")
        sys.exit(1)
    logging.info(f"Sets of {namespace} without {','.join(exclude)}: {','.join(sets)}")
    return ','.join(sets)

def create_aerospike_backup(host, port, namespace, sets, backup_name):
    if aerospikeExcludeSets:
        sets = namespace_sets_except(host, port, namespace, aerospikeExcludeSets)
    backup_name = f"{filePrefix}{backup_name}"
    if useCompression:
        compress_options = f"--compress zstd --compression-level {compressionLevel}"
        backup_name = f"{backup_name}.zstd"
    else:
        compress_options = ""
    cmd = f'asbackup --host {host} --port {port} --namespace {namespace} {"--set "+sets if sets != "" else ""} {compress_options} --output-file {namespace}_{backup_name}'
    process = subprocess.run(cmd, shell=True)
    if process.returncode == 0:
        logging.info(f"Successfully created backup {namespace}_{backup_name}")
    else:
        logging.error(f"Backup {namespace}_{backup_name} creation failed with return code {process.returncode}")
        send_to_telegram(telergamApiToken, telegramChatId, "Aerospike-backup: backup creation failed")
        sys.exit(1)

def check_remote_exists_s3(bucket_name, bucket_dir, backup_name):
    try:
        s3_client.head_bucket(Bucket=bucket_name)
    except ClientError as error:
        if error.response['Error']['Code'] == "404":
            logging.error(f"The s3 bucket {bucket_name} does not exist")
            send_to_telegram(telergamApiToken, telegramChatId, f"Aerospike-backup: the s3 bucket {bucket_name} does not exist. Skip upload")
            sys.exit(1)
        elif error.response['Error']['Code'] == "403":
            logging.error(f"AWS boto3 client unauthorized. {format(str(error))}")
            send_to_telegram(telergamApiToken, telegramChatId, f"Aerospike-backup: AWS boto3 client unauthorized. {format(str(error))}")
            sys.exit(1)
        else:
            logging.error(f"Exception raised. {format(str(error))}")
            send_to_telegram(telergamApiToken, telegramChatId, f"Aerospike-backup: Exception raised. {format(str(error))}")
            sys.exit(1)
    else:
        try:
            s3_client.head_object(Bucket=bucket_name, Key=f"{bucket_dir}/{backup_name}")
        except ClientError as error:
            if error.response['Error']['Code'] == "404":
                return False
            elif error.response['Error']['Code'] == "403":
                logging.error(f"AWS boto3 client unauthorized. {format(str(error))}")
                send_to_telegram(telergamApiToken, telegramChatId, f"Aerospike-backup: AWS boto3 client unauthorized. {format(str(error))}")
                sys.exit(1)
            else:
                logging.error(f'Exception raised. {format(str(error))}')
                send_to_telegram(telergamApiToken, telegramChatId, f"Aerospike-backup: Exception raised. {format(str(error))}")
                sys.exit(1)
        else:
            return True

def upload_to_s3(bucket_name, bucket_dir, backup_name):
    if os.path.isfile(backup_name):
        try: 
            s3_client.upload_file(backup_name, bucket_name, f"{bucket_dir}/{backup_name}")
            logging.info(f"Uploaded {backup_name} to s3://{bucket_name}/{bucket_dir}")
        except boto3.exceptions.S3UploadFailedError as error:
            logging.error(f"Failed upload {backup_name} to s3://{bucket_name}/{bucket_dir} with error: {format(str(error))}")
            send_to_telegram(telergamApiToken, telegramChatId, f"Aerospike-backup: failed upload {backup_name} to s3://{bucket_name}/{bucket_dir}")
            sys.exit(1)
    else:
        logging.error(f"Cant find {bucket_dir}/{backup_name} locally. Skip upload")
        sys.exit(1)

def check_remote_exists_gcs(bucket_name, bucket_dir, backup_name):
    try:
        bucket = gcs_client.bucket(bucket_name)
        if bucket.exists():
            stats = storage.Blob(bucket=bucket, name=f"{bucket_dir}/{backup_name}").exists(gcs_client)
            return stats
        else:
            logging.error(f"The gcs bucket {bucket_name} does not exist")
            send_to_telegram(telergamApiToken, telegramChatId, f"Aerospike-backup: the gcs bucket {bucket_name} does not exist. Skip upload")
            sys.exit(1)
    except api_core.exceptions.Forbidden as error:
        logging.error(f'Permission denied. {format(str(error))}')
        send_to_telegram(telergamApiToken, telegramChatId, f"Aerospike-backup: permission denied. {format(str(error))}")
        sys.exit(1)
    except Exception as error:
        logging.error(f'Exception raised. {format(str(error))}')
        send_to_telegram(telergamApiToken, telegramChatId, f"Aerospike-backup: exception raised. {format(str(error))}")
        sys.exit(1)

def upload_to_gcs(bucket_name, bucket_dir, backup_name):
    bucket = gcs_client.bucket(bucket_name)
    if os.path.isfile(backup_name):
        try:
            blob = bucket.blob(f"{bucket_dir}/{backup_name}")
            blob.upload_from_filename(f"{backup_name}")
            logging.info(f"Uploaded {backup_name} to gs://{bucket_name}/{bucket_dir}")
        except Exception as error:
            logging.error(f"Failed upload {backup_name} to gs://{bucket_name}/{bucket_dir} with error: {format(str(error))}")
            send_to_telegram(telergamApiToken, telegramChatId, f"Aerospike-backup: failed upload {backup_name} to gs://{bucket_name}/{bucket_dir}")
            sys.exit(1)
    else:
        logging.error(f"Cant find {bucket_dir}/{backup_name} locally. Skip upload")
        sys.exit(1)

def delete_local_backup(backup_path):
    if os.path.isfile(backup_path):
        os.remove(backup_path)
        logging.info(f"Deleted {backup_path} locally")
    elif os.path.isdir(backup_path):
        shutil.rmtree(backup_path)
        logging.info(f"Deleted {backup_path} locally")
    else:
        logging.info(f"Cant find {backup_path} locally. Skip deletion")

def main():
    disk_space_check(backupDir, backupDiskThreshold)
    os.chdir(backupDir)
    for namespace in aerospikeNamespaces:
        create_aerospike_backup(aerospikeHost,aerospikePort,namespace,aerospikeSets,backupName)
    for index, file in enumerate(sorted(os.listdir(backupDir), reverse=True, key=os.path.getmtime)):
        if remoteStorage == "gcs":
            if not check_remote_exists_gcs(bucketName, bucketDir, file):
                upload_to_gcs(bucketName, bucketDir, file)
        if remoteStorage == "s3":
            if not check_remote_exists_s3(bucketName, bucketDir, file):
                upload_to_s3(bucketName, bucketDir, file)
        if deleteLocally and index >= skipWhenDelete:
            delete_local_backup(file)


if __name__ == "__main__":
    main()