output "api_endpoints" {
  description = "Host name of each API."
  value       = { for k, v in google_api_gateway_gateway.this : k => v.default_hostname }
}
