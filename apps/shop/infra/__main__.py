# Pulumi's entry point. Pulumi runs the program and its providers in this
# directory, so the bundles' relative paths ($DEPLOY_ASSETS) mean the same
# to both.
import shop_infra

shop_infra.main()
