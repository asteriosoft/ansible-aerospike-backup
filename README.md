Aerospike-backup
=========

Role for scheduled aerospike backups

Role Variables
--------------

See `defaults/main.yml`. Selecting what is backed up:

- `aerospike_backup_sets`: comma-separated sets to back up (default: all sets)
- `aerospike_backup_exclude_sets`: all sets except these, the set list is read with
  `asinfo` at backup time (records without a set are not backed up in this mode)
- `aerospike_backup_job_name`: name of an additional backup job on the same host; the job
  gets its own script (`/usr/bin/aerospike-backup-<name>.py`), cron entry, log
  (`/var/log/aerospike-backup-<name>.log`) and local dir (`/tmp/aerospike-backup-<name>`)
- `aerospike_backup_file_prefix`: inserted after `<namespace>_` in the backup file name

Example Playbook
----------------
```
- hosts: servers
  become: yes
  gather_facts: yes

  vars:
    aerospike_backup_namespaces: 
      - "test1"
      - "test2"
    aerospike_backup_local_dir: "/tmp/aerospike-backup"
    aerospike_backup_remote_storage: "s3"
    aerospike_backup_bucket_name: "backups"
    aerospike_backup_bucket_dir: "aerospike"
    aerospike_backup_use_compression: true
    aerospike_backup_delete_locally: true
    aerospike_backup_skip_when_delete_locally: 0
      
  roles:
    - aerospike-backup
```

Two jobs: a large set once a day, everything else every 6 hours
```
  roles:
    - role: aerospike-backup
      aerospike_backup_exclude_sets: [PUC]
      aerospike_backup_cron_hour: "*/6"
    - role: aerospike-backup
      aerospike_backup_job_name: puc
      aerospike_backup_sets: PUC
      aerospike_backup_file_prefix: PUC_
      aerospike_backup_cron_hour: 3
```
