resource "google_api_gateway_api" "this" {
  for_each = var.apis
  provider = google-beta

  api_id = "${var.name}-${replace(each.key, "_", "-")}"
}

resource "google_api_gateway_api_config" "this" {
  for_each = var.apis
  provider = google-beta

  api                  = google_api_gateway_api.this[each.key].api_id
  api_config_id_prefix = "config-"

  openapi_documents {
    document {
      path     = "openapi.json"
      contents = base64encode(jsonencode(local.documents[each.key]))
    }
  }

  gateway_config {
    backend_config {
      google_service_account = var.gateway_service_account
    }
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "google_api_gateway_gateway" "this" {
  for_each = var.apis
  provider = google-beta

  gateway_id = "${var.name}-${replace(each.key, "_", "-")}"
  api_config = google_api_gateway_api_config.this[each.key].id
  region     = var.gateway_region
}

locals {
  # API Gateway reads OpenAPI 2.0. A caller must send a Google-signed ID token for the audience
  # when the design asks for authentication.
  documents = {
    for key, api in var.apis : key => {
      swagger             = "2.0"
      info                = { title = "${var.name}-${key}", version = "1.0.0" }
      schemes             = ["https"]
      produces            = ["application/json"]
      securityDefinitions = api.require_auth ? local.google_id_token : {}
      security            = api.require_auth ? [{ google_id_token = [] }] : []
      paths = {
        for backend, route in api.routes : route => {
          for verb in ["get", "post", "put", "delete"] : verb => {
            operationId = "${verb}_${backend}"
            responses   = { "200" = { description = "OK" } }
            "x-google-backend" = {
              address      = var.function_urls[backend]
              jwt_audience = var.function_urls[backend]
            }
          }
        }
      }
    }
  }

  google_id_token = {
    google_id_token = {
      authorizationUrl     = ""
      flow                 = "implicit"
      type                 = "oauth2"
      "x-google-issuer"    = "https://accounts.google.com"
      "x-google-jwks_uri"  = "https://www.googleapis.com/oauth2/v3/certs"
      "x-google-audiences" = var.api_audience
    }
  }
}
