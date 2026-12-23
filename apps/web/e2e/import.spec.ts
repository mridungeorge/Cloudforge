// A design starts from existing Terraform, read in the browser, and is compared with its options (252, 253).
import { expect, test } from "@playwright/test";

test("import a state file without uploading it, then compare options and use one", async ({ page }) => {
  await page.request.post("/api/v1/auth/signup", {
    data: { email: "import@example.com", password: "a long enough password" },
  });
  const secret = "hunter2-never-sent";
  const resource = (type: string, values: object) => ({ mode: "managed", type, name: "main", values });
  const state = {
    values: {
      root_module: {
        resources: [
          resource("aws_vpc", { cidr_block: "10.4.0.0/16" }),
          resource("aws_lb", { name: "shop", load_balancer_type: "application" }),
          resource("aws_nat_gateway", { region: "ap-southeast-2" }),
          resource("aws_autoscaling_group", { name: "web", min_size: 2, max_size: 5 }),
          resource("aws_launch_template", { instance_type: "m7i.large" }),
          resource("aws_db_instance", { identifier: "orders", engine: "postgres", instance_class: "db.m7g.large", multi_az: true, password: secret }),
          resource("aws_iam_role", { name: "helper" }),
        ],
      },
    },
  };
  const sent: string[] = [];
  page.on("request", (r) => sent.push(r.postData() ?? ""));
  await page.goto("/projects");
  await page.getByLabel("Project name").fill("existing shop");
  await page.getByText("Or start from what you already run").click();
  const panel = page.getByRole("region", { name: "Import Terraform" });
  await panel.getByLabel("Terraform state file").setInputFiles({
    name: "current.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(state)),
  });
  await expect(panel).toContainText("Found 8 parts on AWS"); // four parts, the network and its three groups
  await expect(panel).toContainText("Connect the parts yourself");
  await panel.getByRole("button", { name: "Create the design" }).click();
  await expect(page.locator(".react-flow__node", { hasText: "orders" })).toBeVisible();
  expect(sent.join("")).not.toContain(secret);

  await page.getByRole("button", { name: "Improve", exact: true }).click();
  await page.getByRole("button", { name: "Compare design options" }).click();
  const options = page.getByRole("region", { name: "Design options" });
  await expect(options.getByRole("columnheader", { name: /Lowest cost/ })).toBeVisible();
  await expect(options.getByRole("row", { name: /Cost a month/ })).toContainText("USD");
  await options.getByRole("button", { name: "Use: Simplest to run" }).click();
  await expect(page.locator(".react-flow__node", { hasText: "ECS on Fargate" })).toBeVisible();
  await expect(options).toContainText("your design already does this");
});
