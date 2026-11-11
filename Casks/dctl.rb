cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.20"
  sha256 arm:   "bd072a072e3e98df42e4c84237a87e27ed6cd22ed9a204c7265f70dabef4e3e1",
         intel: "0dc64b975164271996e040001ed67be3ed24b9f5c496b7615fc60af08096d3ab"

  url "https://github.com/vishal-9878/dctl/releases/download/v#{version}/dctl-#{version}-macos-#{arch}.pkg"
  name "dctl"
  desc "Agentless desktop app for Docker and PM2 on many servers, over SSH"
  homepage "https://github.com/vishal-9878/dctl"

  livecheck do
    url :url
    strategy :github_latest
  end

  pkg "dctl-#{version}-macos-#{arch}.pkg"

  uninstall pkgutil: "io.github.vishal-9878.dctl",
            delete:  [
              "/Applications/dctl.app",
              "/usr/local/bin/dctl",
              "/usr/local/bin/dctl-ui",
              "/usr/local/lib/dctl",
            ]

  zap trash: [
    "~/.cache/dctl",
    "~/.config/dctl",
  ]
end
