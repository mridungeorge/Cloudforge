output "function_names" {
  description = "Function name by node."
  value       = { for k, v in google_cloudfunctions2_function.this : k => v.name }
}

output "function_urls" {
  description = "Function address by node."
  value       = { for k, v in google_cloudfunctions2_function.this : k => v.service_config[0].uri }
}
