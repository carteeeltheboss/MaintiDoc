ALTER TABLE embedding_profiles ADD CONSTRAINT embedding_profiles_id_modality_key UNIQUE (id, modality);

ALTER TABLE document_revisions
    DROP CONSTRAINT document_revisions_text_profile_id_fkey,
    DROP CONSTRAINT document_revisions_image_profile_id_fkey,
    ADD COLUMN text_modality text GENERATED ALWAYS AS ('text'::text) STORED,
    ADD COLUMN image_modality text GENERATED ALWAYS AS ('image'::text) STORED,
    ADD CONSTRAINT document_revisions_text_profile_fk
        FOREIGN KEY (text_profile_id, text_modality) REFERENCES embedding_profiles (id, modality),
    ADD CONSTRAINT document_revisions_image_profile_fk
        FOREIGN KEY (image_profile_id, image_modality) REFERENCES embedding_profiles (id, modality);
