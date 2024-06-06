Aerospike-backup
=========

Role for scheduled aerospike backups

Role Variables
--------------

To do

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

