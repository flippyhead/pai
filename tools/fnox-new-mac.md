# Add a Mac to the shared fnox store

All Macs share one age-encrypted fnox config in iCloud Drive (`fnox/config.toml`).
Each Mac has its own private key at `~/.config/fnox/age.txt`. Never copy or sync that file.

## On the new Mac

1. Install the tools: `brew install fnox age`.
2. If `~/.config/fnox/config.toml` already exists, copy it to `~/.config/fnox/backups/` and note its secrets. Any that the shared store lacks must be added in the last section.
3. Create this Mac's key and print its public key:

   ```sh
   umask 077
   mkdir -p ~/.config/fnox
   age-keygen -pq=false -o ~/.config/fnox/age.txt
   age-keygen -y ~/.config/fnox/age.txt
   ```

   Keep `-pq=false`: newer `age` versions create post-quantum keys by default, and those can't be mixed with the existing keys.
4. Link the shared config:

   ```sh
   ln -sfn "$HOME/Library/Mobile Documents/com~apple~CloudDocs/fnox/config.toml" ~/.config/fnox/config.toml
   ```

## On a Mac that already has access

1. Back up the store: `cp ~/.config/fnox/config.toml ~/.config/fnox/backups/config.$(date +%F).toml` (create the folder if needed).
2. Add the new public key to `recipients` under `[providers.age]` in `~/.config/fnox/config.toml`.
3. Re-encrypt every secret to all the keys: `fnox reencrypt -p age`.

## Check

Once iCloud has synced, run on the new Mac:

```sh
fnox list                    # same names as on the other Macs
fnox check --all --strict    # exits 0
```

This decrypts every secret without printing values. Keep both flags: plain `fnox check` passes even when this Mac can't open the store.

Then add any secrets that only the new Mac had: `fnox set --global NAME`, with the value from stdin or the prompt. If a name exists in both places with different values, decide which one keeps the name first.

## Day to day

- Write from one Mac at a time and let iCloud sync before writing from another. The store is a single file, so overlapping changes can leave a conflict copy next to it.
- To remove a Mac, delete its key from `recipients` and run `fnox reencrypt -p age`. It could already read the old values, so rotate them if it was lost or stolen.
