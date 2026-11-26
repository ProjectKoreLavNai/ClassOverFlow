# ClassOverFlow

## Assignment file storage

Assignment submissions and instruction attachments use the private Supabase Storage bucket
`private-course-files`. Configure `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` in the
backend environment. Keep the service-role key server-side; never expose it to the frontend.
The bucket must exist in the Supabase project.

Existing assignment file records that point to local paths must be migrated to this bucket
before those files can be downloaded or verified. Run
`python scripts/migrate_assignment_files_to_supabase.py` to validate the existing files, then
rerun with `--apply` using a database account allowed to update all assignment file records.
Keep the local directory until migration and file access have been verified.