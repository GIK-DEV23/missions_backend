# Spending alarm. Note: it covers the WHOLE account (all projects), because
# per-project budgets need cost-allocation tags activated first. Creating one
# also completes the free plan's "Set up a cost budget" activity (+$20 credit).
variable "budget_monthly_usd" {
  type        = number
  description = "Monthly account-wide budget. Alerts at 80% actual and 100% forecast."
  default     = 20
}

variable "budget_alert_email" {
  type        = string
  description = "Email for budget alerts. Empty = create the budget without alerts (set it in terraform.tfvars)."
  default     = ""
}

resource "aws_budgets_budget" "account" {
  name         = "account-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.budget_monthly_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  # Count usage BEFORE credits: with credits included, the net cost is ~$0
  # and the alarm would never fire while credits are being used up.
  cost_types {
    include_credit = false
    include_refund = false
  }

  dynamic "notification" {
    for_each = var.budget_alert_email != "" ? [
      { type = "ACTUAL", threshold = 80 },
      { type = "FORECASTED", threshold = 100 },
    ] : []
    content {
      comparison_operator        = "GREATER_THAN"
      notification_type          = notification.value.type
      threshold                  = notification.value.threshold
      threshold_type             = "PERCENTAGE"
      subscriber_email_addresses = [var.budget_alert_email]
    }
  }
}
