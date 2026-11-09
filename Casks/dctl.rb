cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.13"
  sha256 arm:   "80e1c6adfe2f7221ce027da2e05c00eb32efb0f3b59f4263fff7712f7254c7be",
         intel: "b9ea8cff7b32e2b4674d3fb4f36a758e8f7b175d41444f346c3a11a70ad151ed"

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
