-- A copy of the database (staging, a development build, a restored backup)
-- must not act as the live one towards the lead sources: every channel is
-- switched off and the credentials that call a source are dropped. The
-- address and the keys that only check incoming calls are kept, so the copy
-- still shows how the channel is set up.
--
-- Odoo runs this file from the code on disk, which can be newer than the
-- database it is run on (a staging copy is neutralised before its modules
-- are upgraded). So a column added after the first release is only touched
-- when it is there: an unknown column would stop the whole neutralisation.
UPDATE lead_hub_channel
   SET enabled = false,
       access_token = NULL,
       last_error = NULL,
       setup_state = CASE
           WHEN code = 'facebook_leads' OR setup_state = 'todo' THEN 'todo'
           ELSE 'ready'
       END;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = 'lead_hub_channel'
                  AND column_name = 'source_api_key') THEN
        UPDATE lead_hub_channel
           SET source_api_key = NULL,
               source_api_secret = NULL,
               source_subscribed_at = NULL;
    END IF;
END $$;
