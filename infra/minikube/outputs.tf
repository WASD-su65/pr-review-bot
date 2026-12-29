output "namespace" {
  value = kubernetes_namespace.app.metadata[0].name
}

output "service_name" {
  value  = kubernetes_service.app.metadata[0].name
}

output "image" {
  value = "${var.image}:${var.image_tag}"
}