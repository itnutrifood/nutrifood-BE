# Asset Upload Plan

## Decision

Use short-lived presigned `PUT` URLs so admin clients upload directly to Cloudflare R2.
FastAPI owns authorization, key generation, validation, and the final public URL, but does
not proxy the upload body.

The HTTP API is global: `/api/v1/admin/assets/uploads`. Callers provide an explicit
`purpose`, and a policy registry maps that purpose to its MIME allowlist, limits, byte
validator, pending prefix, and public prefix. Entity modules consume the completed asset;
they do not own separate upload endpoints.

This fits the current product model because `products.images` already stores the public
URL, dimensions, and byte size. Upload IDs become immutable R2 object names, so phase one
does not require a database migration or trust client-supplied filenames.

## Phase 1: product images

Implemented flow:

1. An authenticated admin requests an upload with `purpose=product_image`, an allowed
   media type, and a size.
2. The API generates a UUID key under `pending/products/images/` and signs a 15-minute R2
   `PutObject` URL whose `Content-Type` is part of the signature.
3. The admin client uploads the raw file directly to R2.
4. The admin client completes the upload through the API.
5. The API uses `HeadObject` and conditional `GetObject` to enforce the declared size,
   MIME type, 5 MiB limit, valid image encoding, and 4096-pixel dimension limit.
6. The API copies the verified object to an immutable `products/images/<uuid>.<ext>` key,
   sets long-lived cache metadata, deletes the pending object, and returns a canonical
   asset payload with typed image metadata.

Completion is idempotent. A retry validates and returns an already-promoted object.

Product image URLs are single-product resources and cannot be reused. Product updates delete
managed R2 images removed from the product's new image array, and product deletion removes
all managed product images. Strict public-origin and `products/images/` checks prevent cleanup
from deleting external URLs or objects belonging to another asset purpose. Cleanup also
requires the server-generated UUID filename and an extension allowed by the product policy.
Once Celery workers are available, move failed R2 deletions to a durable retry queue so an R2
outage after a committed product mutation cannot leave a permanent orphan.

## Operational requirements

- Scope the R2 API token to Object Read & Write on only the asset bucket.
- Use the R2 S3 API domain for presigned uploads and a custom domain for public delivery.
- Allow only the admin frontend origin and the `PUT`/`Content-Type` combination in R2 CORS.
- Block `/pending/` on the public custom domain.
- Expire `pending/products/images/` with a one-day R2 lifecycle rule.
- Treat presigned URLs as bearer credentials and keep them out of logs.

## Next phases

1. Add alt text and explicit image ordering when product content requirements are known.
2. Add an asset record and normalized product-to-asset relation when the application needs
   audit history, durable deletion retries, draft cleanup, or reuse across multiple entities.
3. Add derivative generation (thumbnail and responsive formats) behind the same completion
   service without changing the upload initiation contract.
4. Add other asset purposes by registering separate allowlists, limits, validators, and
   key prefixes. Image purposes may share the image validator, but documents and video
   must use purpose-appropriate validation.
5. Add metrics for initiated, completed, rejected, and abandoned uploads before expanding
   upload access beyond authenticated admins.
