cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.14"
  sha256 arm:   "011d6bc90c27a37d73c5748d653f396de1f1cc5f7367e1d9ae7bd581a1bab212",
         intel: "03da83e18bcc676ce8e458e66b55c79136f82ecbaa395c97b4e73c8ea5177b73"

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
