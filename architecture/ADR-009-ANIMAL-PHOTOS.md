# ADR-009 — Animal photos: captured on the tablet or the web, checked and stored by the farm server

**Status:** Accepted (v0.8.17, master prompt Package 10)

## Context
An animal record has had a `photo_path` column and the app a `PhotoSlot` widget since the first tablet build, but nothing could take or upload a photo: the slot showed the demo farm's bundled pictures or a placeholder. The master prompt (Package 10) asks for animal photos from the camera or the gallery, uploaded, with thumbnails, permissions and an offline queue — on the Android tablet and in the browser (ADR-004: one Flutter codebase).

Two foundational dependencies are needed, which `CLAUDE.md` asks to record before they are introduced.

## Decision
- **Capture: `image_picker`** (Flutter, first-party plugin; Android camera and gallery, and the browser's file and camera input through `image_picker_for_web`). The picture is taken at most 1,600 px on its long side at JPEG quality 85, so a photo is a few hundred KB, not the camera's full 12 MP.
- **Upload: JSON with the image in base64**, `POST /animals/{id}/photos`, not multipart. The tablet's offline outbox (SQLite on Android, SQLite-in-WebAssembly over IndexedDB in the browser, ADR-004) stores JSON writes with their `Idempotency-Key`. A photo taken in the barn with no network waits there like any other record, and a replay is stored once. Uploads are capped at 8 MB decoded.
- **Processing on the server: Pillow** (Python imaging library). The server does not trust the client:
  - it opens the bytes as an image, refusing anything that is not a JPEG, PNG or WebP, and anything over 40 megapixels;
  - it applies the EXIF orientation;
  - it **drops all metadata**, including GPS (a farm's location is not published with its animals' photos);
  - it re-encodes the photo as JPEG at most 1,600 px, and a 320 px thumbnail.
- **Storage:** files under the farm server's media directory (`FARMOS_MEDIA_DIR`, default `backend/media/`), one folder per farm, named by the SHA-256 of their content. The database (`animal_photos`) keeps who, when, which animal, the sizes, the hashes and the status.
- **Serving: authenticated, farm-scoped, stable.** A photo's address is `/api/v1/animal-photos/{id}/file?size=thumb|full` on the farm server. It serves the file only to a signed-in person of the photo's farm who may see the animals: 401 without the sign-in, 404 to another farm or for a removed photo. It is never a public media URL, and never a link that works without the sign-in. The app sends its sign-in with each image request (`Image.network` headers, on Android and on the web's CanvasKit renderer). The address does not change, so the same photo appears on every authorized device after sync, and an image cache can keep it.
- **Reference, not path:** the farm's records hold `animal-photo:<id>`, which the API answers as that address; a device's file path is never the remote identity. The reference cannot be typed into an animal by hand (422): it is set by the photo service only, so no one can point an animal at another farm's photo.
- **History:** a photo is never overwritten. Removing one marks it removed with the reason and who removed it; the file stays until a retention policy says otherwise. One photo of an animal is its primary; `animals.photo_path` follows it, so existing screens show it unchanged.
- **Who:** taking and removing photos needs Animals create (or edit); seeing them needs Animals view; another farm gets 404.

## Consequences
- The tablet works offline as before: a photo taken offline shows at once from the device (the queued write's bytes) and is uploaded on the next sync.
- A browser asks for camera permission (HTTPS or localhost), as for the QR scan.
- The server needs Pillow (`requirements.txt`) and a writable media directory. A backup must include `FARMOS_MEDIA_DIR` as well as the database.
- Not decided here: object storage (S3-compatible) for many farms, video, photos of other records (fields, equipment, Mouneh products). The same table shape and endpoint pattern extend to them.
