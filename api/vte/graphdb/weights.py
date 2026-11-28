"""Link strength per shared identifier type (used by the graph link query)."""
WEIGHTS = {"BankAccount": 1.0, "PAN": 0.9, "GSTIN": 0.9, "Signatory": 0.5, "Phone": 0.4,
           "Address": 0.3, "EmailDomain": 0.2}
REGISTERED_AGENT_ADDRESS_WEIGHT = 0.1
