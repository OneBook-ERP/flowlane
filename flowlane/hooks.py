app_name = "flowlane"
app_title = "Flowlane"
app_publisher = "Onebook"
app_description = "Client business process mapping tool"
app_email = "tools.zenpivot@gmail.com"
app_license = "agpl-3.0"

# Serve the Vue SPA at /flowlane (built into www/flowlane.html).
website_route_rules = [
	{"from_route": "/flowlane/<path:app_path>", "to_route": "flowlane"},
]

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "flowlane",
# 		"logo": "/assets/flowlane/logo.png",
# 		"title": "Flowlane",
# 		"route": "/flowlane",
# 		"has_permission": "flowlane.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/flowlane/css/flowlane.css"
# app_include_js = "/assets/flowlane/js/flowlane.js"

# include js, css files in header of web template
# web_include_css = "/assets/flowlane/css/flowlane.css"
# web_include_js = "/assets/flowlane/js/flowlane.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "flowlane/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "flowlane/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "flowlane.utils.jinja_methods",
# 	"filters": "flowlane.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "flowlane.install.before_install"
# Idempotent setup (roles, permissions, seed masters). Runs on fresh install AND
# on every migrate, because patches.txt patches do NOT execute on a fresh install.
after_install = "flowlane.setup.ensure_setup"
after_migrate = "flowlane.setup.ensure_setup"

# Uninstallation
# ------------

# before_uninstall = "flowlane.uninstall.before_uninstall"
# after_uninstall = "flowlane.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "flowlane.utils.before_app_install"
# after_app_install = "flowlane.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "flowlane.utils.before_app_uninstall"
# after_app_uninstall = "flowlane.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "flowlane.build.after_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "flowlane.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"*": {
		"after_insert": "flowlane.intel.govern.capture.on_after_insert",
		"on_submit": "flowlane.intel.govern.capture.on_submit",
		"on_cancel": "flowlane.intel.govern.capture.on_cancel",
		"on_update": "flowlane.intel.govern.capture.on_update",
		"on_update_after_submit": "flowlane.intel.govern.capture.on_update",
	},
	"Intel Settings": {"on_update": "flowlane.intel.govern.capture.clear_cache"},
	"Intel Cycle": {
		"on_update": "flowlane.intel.govern.capture.clear_cache",
		"on_trash": "flowlane.intel.govern.capture.clear_cache",
		"after_delete": "flowlane.intel.govern.capture.clear_cache",
	},
	"Flowlane Map Step": {
		"validate": "flowlane.intel.design.guard.validate_map_step",
		"on_trash": "flowlane.intel.design.guard.validate_map_step",
	},
	"Flowlane Process Map": {
		"validate": "flowlane.intel.design.guard.validate_process_map",
		"on_trash": "flowlane.intel.design.guard.validate_process_map",
	},
	"Intel Gap": {"validate": "flowlane.intel.design.guard.validate_map_entity"},
	"Intel Requirement": {"validate": "flowlane.intel.design.guard.validate_map_entity"},
	"Intel Rule": {"validate": "flowlane.intel.design.guard.validate_map_entity"},
	"Intel Role Matrix Row": {"validate": "flowlane.intel.design.guard.validate_map_entity"},
	"Intel Scope Item": {"validate": "flowlane.intel.design.guard.validate_map_entity"},
	"Intel Context Item": {"validate": "flowlane.intel.design.guard.validate_map_entity"},
	"Intel Decision": {"validate": "flowlane.intel.design.guard.validate_map_entity"},
	"Intel Acceptance Test": {"validate": "flowlane.intel.design.guard.validate_map_entity"},
	"Intel Build Artefact": {"validate": "flowlane.intel.design.guard.validate_map_entity"},
	"Intel UAT Run": {"validate": "flowlane.intel.design.guard.validate_map_entity"},
	"Intel Setting Choice": {"validate": "flowlane.intel.design.guard.validate_map_entity"},
	"Intel Output Item": {"validate": "flowlane.intel.design.guard.validate_map_entity"},
	"Intel Integration": {"validate": "flowlane.intel.design.guard.validate_map_entity"},
	"Intel Migration Entity": {"validate": "flowlane.intel.design.guard.validate_map_entity"},
}
# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

scheduler_events = {
	"hourly": ["flowlane.intel.govern.job.scheduled_mine_hourly"],
	"daily": ["flowlane.intel.govern.job.scheduled_mine_daily"],
}

# scheduler_events = {
# 	"all": [
# 		"flowlane.tasks.all"
# 	],
# 	"daily": [
# 		"flowlane.tasks.daily"
# 	],
# 	"hourly": [
# 		"flowlane.tasks.hourly"
# 	],
# 	"weekly": [
# 		"flowlane.tasks.weekly"
# 	],
# 	"monthly": [
# 		"flowlane.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "flowlane.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "flowlane.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "flowlane.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "flowlane.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["flowlane.utils.before_request"]
# after_request = ["flowlane.utils.after_request"]

# Job Events
# ----------
# before_job = ["flowlane.utils.before_job"]
# after_job = ["flowlane.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"flowlane.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

